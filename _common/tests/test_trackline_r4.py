import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy.stats import binom

from _common.io_manifest import git_revision, sha256_file
from ncei.swath import cli as swath_cli
from ncei.swath.qc_products import JAMSTEC_REFERENCE
from ncei.swath.source_layers import SOURCE_VIEWS
from ncei.trackline import global_bias, global_disposition, global_grid, global_grid_audit
from ncei.trackline.__main__ import main as trackline_main
from ncei.trackline.scale_screening import colocated_controls, fit_scale_actions, scale_decision, sign_interval_edge
from ncei.trackline.validation_products import core_frame
from ncei.trackline.validation_swath import STRICT_NAME, SWATH_NAME


def grid_rows(lon_bins):
    return pd.DataFrame({
        "cell_id": [f"1min_5400_{lon}" for lon in lon_bins], "lon_bin": lon_bins, "lat_bin": 5400,
        "lon_center": [-180 + (lon + 0.5) / 60 for lon in lon_bins], "lat_center": 0.5 / 60,
    })


def write(frame, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)


def test_scale_uses_block_medians_and_preserves_a_rejections():
    sizes = [45, 4, 4, 4, 4, 4, 4, 4]
    blocks = np.repeat(np.arange(len(sizes)), sizes)
    reference = np.full(len(blocks), 4000.)
    cells = pd.DataFrame(dict(block=blocks, mb=reference, mb_sigma=0.,
                              median_depth_m=reference * np.where(blocks == 0, 1.5, 1.875)))
    assert scale_decision(cells, 0., np.nan)[:2] == ("correct_scale", 1.875)
    assert scale_decision(cells.assign(median_depth_m=reference * 2.6), 0., np.nan)[0] == "reject_unmatched_scale"
    assert scale_decision(cells.assign(median_depth_m=reference * 2.6), 6400., np.nan)[0] == "keep_A"
    assert scale_decision(cells.assign(mb_sigma=151.), 0., np.nan)[3:5] == (0, 0)
    assert scale_decision(cells.assign(median_depth_m=reference * (1555 / 1500)), 0., 1555.)[:2] == (
        "correct_scale", 1555 / 1500)
    for n in (6, 8, 41, 90, 200, 2000, 64800):
        assert sign_interval_edge(n) == int(binom.ppf(.025, n, .5))
    additive = pd.DataFrame({"track_id": ["a", "b"], "source_type": "ncei_nc",
                             "bias_m": [800., np.nan], "disposition": ["reject", "keep_raw"]})
    decisions = fit_scale_actions(cells.assign(track_id="a", source_type="ncei_nc"), additive, pd.Series(dtype=float))
    assert decisions.scale_action.tolist() == ["A_reject", "keep_A"]
    assert decisions.scale_reason.tolist() == ["additive_disposition_rejected", "insufficient_scale_controls"]


def test_scale_controls_use_same_block_neighbors_and_file_sigma():
    mb = grid_rows([58, 59, 60]).assign(representative_depth_m=[1000., 1200., 2000.], mb_file_sigma_m=[0., 0., 55.])
    sb = grid_rows([59, 60, 61]).assign(track_id="A", source_type="ncei_nc", median_depth_m=1200.)
    controls = colocated_controls(sb, mb)
    assert controls.lon_bin.tolist() == [59, 60]
    assert controls.mb_sigma.tolist() == [100., 55.]


def test_source_views_rebuild_depths_from_eligible_files_and_fallback(tmp_path, monkeypatch):
    data = tmp_path / "data"
    write(grid_rows([0]).assign(ship_depth_m=995., quality_tier="A_tier", validation_weight=1.,
                                iqr_depth_between_file_cells=13.49), data / JAMSTEC_REFERENCE)
    legacy = core_frame(grid_rows([3, 10, 11, 12]).assign(
        source_provider="ncei_multibeam", representative_depth_m=[1035., 1000., 1000., 1000.], quality_tier="high_confidence"))
    write(legacy, data / "ncei/derived/validation_cells_1min" / STRICT_NAME)
    swath_input = tmp_path / "swath"
    inputs = [
        ("NCEI1", "a", 1000., [0, 1, 4, 5], "ncei", None, "survey-1", False),
        ("mgds:A", "a", 1100., [0, 1, 2, 3, 6], "mgds", "CC BY-NC-SA 3.0", "survey-1", True),
        ("mgds:A", "b", 1130., [1, 2, 6], "mgds", "CC BY 4.0", "survey-1", True),
        ("pangaea:B", "a", 1020., [1, 2, 5], "pangaea", "CC BY 4.0", "survey-2", True),
        ("pangaea:C", "a", 1025., [7], "pangaea", None, "survey-3", True),
        ("pangaea:D", "a", 1045., [9], "pangaea", "CC BY-NC-SA 4.0", "survey-4", True),
    ]
    for cruise, filekey, depth, bins, *_ in inputs:
        write(grid_rows(bins).assign(median_depth_m=depth, n_points_pass=5),
              swath_input / "file_cells_1min" / cruise / f"{filekey}.parquet")
    ledger = pd.DataFrame(inputs, columns=["cruise", "filekey", "depth", "bins", "archive", "license", "group_id", "adopted"])
    write(ledger[["cruise", "filekey", "archive", "license"]], swath_input / "files.parquet")
    groups = tmp_path / "survey_groups.parquet"
    write(ledger[["cruise", "group_id", "adopted"]].drop_duplicates(), groups)
    qc = tmp_path / "qc_r4"
    swath_cli.main(["qc", "--round", "_r4", "--data-root", str(data), "--input-root", str(swath_input),
                    "--qc-output-root", str(qc), "--rule", "tvu", "--survey-groups", str(groups)])
    qc_manifest = json.loads((qc / "run_parameters.json").read_text())
    assert len(qc_manifest["output_sha256"]) == len(SOURCE_VIEWS)
    assert pd.read_parquet(qc / "unit_actions.parquet").set_index("cruise_id").at["NCEI1", "license"] == "public_domain"
    full = pd.read_parquet(qc / SWATH_NAME).set_index("lon_bin")
    assert full.at[1, "median_depth_m"] == 1067.5
    assert full.at[1, "n_cruises"] == 2
    assert full.at[1, "source_archives"] == "mgds|pangaea"
    assert full.at[1, "has_cc_by_nc_sa"]

    strict = tmp_path / "strict_r4"
    assert trackline_main(["validation-cells", "--round", "_r4", "--data-root", str(data),
                           "--swath-qc-root", str(qc), "--strict-output-root", str(strict)]) == 0
    mb = pd.read_parquet(strict / STRICT_NAME).set_index("lon_bin")
    assert mb.at[0, "source_provider"] == "jamstec"
    assert mb.at[0, "swath_source_archives"] == "mgds"
    assert not mb.at[0, "has_mgds"]
    assert mb.at[0, "mb_file_sigma_m"] == 10.
    assert mb.at[1, "source_provider"] == "multi_archive_swath"
    no_mgds = pd.read_parquet(SOURCE_VIEWS[1].path(strict / STRICT_NAME)).set_index("lon_bin")
    no_nc = pd.read_parquet(SOURCE_VIEWS[2].path(strict / STRICT_NAME)).set_index("lon_bin")
    assert no_mgds.loc[[1, 2, 3, 7], "representative_depth_m"].tolist() == [1010., 1020., 1035., 1025.]
    assert no_mgds.at[3, "source_provider"] == "ncei_multibeam"
    assert no_nc.at[1, "representative_depth_m"] == 1075.
    assert no_nc.at[7, "source_provider"] == "pangaea_swath"
    assert 9 not in no_nc.index
    assert 7 not in pd.read_parquet(SOURCE_VIEWS[4].path(strict / STRICT_NAME)).lon_bin.tolist()

    sb = tmp_path / "sb_r4"
    write(grid_rows([0, 1, 2, 3, 6, 7, 9, 20, 21, 22, 23, 24]).assign(
        track_id="a", median_depth_m=970., track_disposition="keep_raw"), sb / "a.parquet")
    grid = tmp_path / "grid_r4"
    assert trackline_main(["global-grid", "--round", "_r4", "--strict-mb", str(strict / STRICT_NAME),
                           "--final-sb", str(sb), "--output-root", str(grid)]) == 0
    manifest = json.loads((grid / "product_manifest.json").read_text())
    assert manifest["code_commit"] == git_revision(Path.cwd())
    assert len(manifest["input_sha256"]) == len(SOURCE_VIEWS) + 1
    assert len(manifest["output_sha256"]) == len(SOURCE_VIEWS) + 1
    assert all(sha256_file(Path(path)) == checksum for path, checksum in manifest["output_sha256"].items())
    partition = "lat_band_10deg=0/part-00000.parquet"
    filtered = pd.read_parquet(grid / "_source_views/without_mgds" / partition).set_index("lon_bin")
    assert filtered.at[6, "source_layer"] == "singlebeam_final"
    assert filtered.at[6, "depth_m"] == 970.
    assert filtered.at[1, "depth_m"] == 1010.
    assert filtered.at[3, "depth_m"] == 1035.
    assert filtered.at[7, "depth_m"] == 1025.
    view_audit = global_grid_audit.audit_source_views(grid)
    assert view_audit["without_mgds"]["multibeam_to_singlebeam"] == 1
    assert view_audit["without_cc_by_nc_sa"]["multibeam_to_singlebeam"] == 1

    r3 = tmp_path / "grid_r3"
    old = pd.read_parquet(grid / partition).iloc[1:].assign(round="_r3")
    old.loc[old.index[0], "depth_m"] += 10.
    write(old, r3 / partition)
    old_tracks, new_tracks = tmp_path / "old_tracks.parquet", tmp_path / "new_tracks.parquet"
    write(pd.DataFrame({"track_id": ["a"], "disposition": ["keep_raw"]}), old_tracks)
    write(pd.DataFrame({"track_id": ["a"], "disposition": ["correct"], "scale_action": ["correct_scale"]}), new_tracks)
    monkeypatch.setattr(global_grid_audit, "OCEAN_SHAPE", (5401, 25))
    monkeypatch.setattr(global_grid_audit, "ocean_occupancy", lambda _, masks: {name: int(mask.sum()) for name, mask in masks.items()})
    audit = tmp_path / "audit.json"
    assert trackline_main(["global-grid-audit", "--round", "_r4", "--r3", str(r3), "--r4", str(grid),
                           "--r3-tracks", str(old_tracks), "--r4-tracks", str(new_tracks), "--ocean-reference", "fixture",
                           "--strict", str(strict / STRICT_NAME), "--swath-qc", str(qc), "--output", str(audit)]) == 0
    comparison = json.loads(audit.read_text())
    assert comparison["grid"]["cell_changes"]["changed"] == 1
    assert comparison["grid"]["ocean_occupancy"]["new_r4"] == 1
    assert comparison["tracks"]["exact_r3_to_r4"] == {"keep_raw": {"correct": 1}}


def test_r4_bias_and_disposition_cli_propagate_scale_metadata(tmp_path, monkeypatch):
    data = tmp_path / "frozen"
    output = tmp_path / "build_r4"
    paths = global_disposition.DispositionPaths.r4(data, output)
    strict = tmp_path / "strict.parquet"
    bins = [block * 60 + within for block in range(6) for within in range(4)]
    depth = np.tile([900., 1000., 1100., 1200.], 6)
    mb = grid_rows(bins).assign(representative_depth_m=depth, mb_file_sigma_m=0.)
    write(mb, strict)
    tracks = pd.DataFrame({"track_id": ["scaled", "zero"], "source_type": "ncei_nc", "source_completeness": "full",
                           "source_path": "fixture", "source_archive": "ncei", "survey_id": "fixture",
                           "instrument_class_pred": "singlebeam"})
    write(tracks, paths.manifest)
    raw = grid_rows(bins).assign(track_id="scaled", source_type="ncei_nc", median_depth_m=1.875 * depth,
                                branch="singlebeam", n_unique_triples=3)
    write(raw, paths.raw / "scaled.parquet")
    headers = pd.DataFrame({"track_id": ["scaled"], "header_survey_id_mismatch": [False],
                            "sound_velocity_assumed_header": ["1500"]})
    write(headers, data / "ncei/derived/processing_revision_20261025/source_corrections/trackline_source_corrections.parquet")
    events = pd.DataFrame({"track_id_first": ["scaled"], "track_id_second": ["scaled"], "source_type_pair": ["nc_x_nc"],
                           "crossing_lon": [-179.], "crossing_lat": [0.], "diff_m": [187.5],
                           "depth_first_m": [1687.5], "depth_second_m": [1875.]})
    write(events, paths.crossover / "crossovers.parquet")
    write(pd.DataFrame({"track_id": ["scaled"], "n_backward_steps": [0]}), paths.crossover / "nc_time_qc.parquet")
    tile = "lon000_lat009"
    monkeypatch.setattr(global_disposition, "TILES", (tile,))
    monkeypatch.setattr(global_disposition.SCRIPT23, "TILES", (tile,))
    monkeypatch.setattr(global_disposition, "VALIDATED_NAMED_DISPOSITIONS", {})
    regional = pd.DataFrame({"region": [tile], "track_id": ["scaled"], "disposition": ["correct"], "reason": ["fixture"],
                             "step23_bias_m": [875.], "step23_applied": [True], "misfit_threshold_m": [100.],
                             "crossover_raw_median_abs_diff_m": [187.5], "crossover_post_median_abs_diff_m": [187.5]})
    write(regional, paths.regional / f"track_quality_{tile}.parquet")
    write(mb.iloc[:1][["cell_id", "lon_center", "lat_center"]].assign(control_depth_m=900., control_source="mb"),
          paths.controls / f"controls_mb_only_{tile}.parquet")
    paths.nested_config.write_text('''candidate:
  tile_size_deg: 10
  block_size_deg: 10
  blocks_per_axis: 1
nested_roles:
  color_formula: (block_lon + 2 * block_lat) mod 5
  inner_training_colors: [0]
  expected_blocks: {inner_training: 1}
''')
    flags = ["--round", "_r4", "--data-root", str(data), "--output-root", str(output)]
    assert trackline_main(["global-bias", *flags, "--strict-mb", str(strict)]) == 0
    assert trackline_main(["global-disposition", *flags]) == 0
    bias = pd.read_parquet(paths.bias).set_index("track_id")
    quality = pd.read_parquet(paths.quality / "track_quality.parquet").set_index("track_id")
    assert bias.scale_action.to_dict() == {"scaled": "correct_scale", "zero": "A_reject"}
    assert quality.disposition.to_dict() == {"scaled": "correct", "zero": "reject"}
    assert quality.at["scaled", "crossover_post_median_abs_diff_m"] == 100.
    for root in (paths.adjusted, output / "file_cells_1min_final_r4"):
        file = pd.read_parquet(root / "scaled.parquet")
        np.testing.assert_array_equal(file.median_depth_m, depth)
        assert file.scale_factor.eq(1.875).all()
        assert file.scale_action.eq("correct_scale").all()
        assert file.scale_reason.eq(bias.at["scaled", "scale_reason"]).all()
        assert not file.bias_applied.any()
    assert not (paths.controls / f"controls_mb_sb_final_{tile}.parquet").exists()
    assert paths.final_controls()[0].exists()


def test_legacy_round_arguments_and_r4_immutable_paths(tmp_path):
    assert global_bias.parse_args([]).round == "_r2"
    assert global_disposition.parse_args([]).round == "_r2"
    final = str(tmp_path / "final_r3")
    assert global_disposition.parse_args(["--final-output-root", final]).round == "_r3"
    assert global_disposition.parse_args(["--round", "_r3", "--final-output-root", final]).round == "_r3"
    with pytest.raises(SystemExit):
        global_disposition.parse_args(["--round", "_r4", "--output-root", final])
    with pytest.raises(SystemExit):
        global_grid.main(["--round", "_r4", "--strict-mb", "strict", "--final-sb", "sb", "--output-root", final])
