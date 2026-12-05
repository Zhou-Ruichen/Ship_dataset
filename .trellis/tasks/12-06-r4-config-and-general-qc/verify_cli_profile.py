"""Replay the eight indexed edit files and two file exclusions through the CLI."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import numpy as np

from _common.cells import encode_cell_key
from ncei.swath import decode, exclusions, file_rules, quality, selection


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config-root", type=Path, required=True)
    ap.add_argument("--t2-root", type=Path, required=True)
    ap.add_argument("--data-root", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--scratch", type=Path, required=True)
    args = ap.parse_args()
    profile = (args.config_root / "r4_processing.json").resolve()
    edits = pd.read_csv(args.t2_root / "proposed_beam_edits.tsv", sep="\t")
    excluded = pd.read_csv(args.t2_root / "proposed_file_exclusions.tsv", sep="\t")
    keys = pd.concat([edits[["cruise", "filekey"]], excluded[["cruise", "filekey"]]])
    frozen = pd.read_parquet(args.t2_root / "frozen_mb183_files.parquet")
    cases = frozen.merge(keys, on=["cruise", "filekey"], validate="one_to_one")
    fixture = args.scratch / "profile_inputs"
    raw = fixture / "raw"
    history = fixture / "ncei/derived/mb_round2"
    for row in cases.itertuples(index=False):
        destination = raw / row.relpath
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists():
            destination.symlink_to(row.source_path)
    for cruise, rows in cases.groupby("cruise"):
        destination = history / cruise / "extraction_manifest.parquet"
        destination.parent.mkdir(parents=True, exist_ok=True)
        rows[["relpath", "filekey", "file_ordinal", "mb_format", "format_note"]].to_parquet(destination, index=False)
    sensitivity = exclusions.REVIEW_SOURCES["beam_sensitivity"]
    for key in ("diagnosis", "staging"):
        destination = history / sensitivity[key]
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists():
            destination.symlink_to(args.data_root / "ncei/derived/mb_round2" / sensitivity[key])
    command = [
        sys.executable, "-m", "ncei.swath", "run", "--processing-config", str(profile),
        "--data-root", str(fixture), "--raw-root", str(raw),
        "--ledger", str(args.data_root / "ncei/manifests/round2_download_log.parquet"),
        "--mbsystem-environment", str(args.data_root / decode.ENVIRONMENT_RELATIVE),
        "--output-root", str(args.output), "--scratch-root", str(args.scratch / "profile_decode"),
        "--workers", "2", "--cruises", *sorted(cases.cruise.unique()),
    ]
    if not (args.output / "run_parameters.json").exists():
        subprocess.run(command, check=True)
    subprocess.run([*command, "--resume"], check=True)
    actual = pd.read_parquet(args.output / "files.parquet").set_index(["cruise", "filekey"])
    expected = cases.set_index(["cruise", "filekey"])
    counts = edits.set_index(["cruise", "filekey"])
    declared = file_rules.load_profile(profile)
    invalid = exclusions.load(declared["exclude_pings"])
    results = []
    for key, proposal in counts.iterrows():
        row = actual.loc[key]
        points = pd.read_parquet(args.t2_root / "profiles" / key[0] / key[1] / "soundings.parquet")
        points["depth_raw"] = points.depth_m
        points["mbio_flag"] = np.zeros(len(points), dtype="uint8")
        nav = points[["epoch_us", "ping_navigation_record_index"]].drop_duplicates().copy()
        assert not nav.epoch_us.duplicated().any()
        nav["esf_ping_multiplicity"] = 0
        keep = quality.apply_edits(points, nav, np.ones(len(points), dtype=bool),
                                   quality.read_esf(Path(row.reviewed_esf_path)))
        keep &= ~selection.excluded_pings(points, invalid.get(key[1], set()))
        assert row.status == "ok", row.error_detail
        assert len(points) == expected.loc[key, "n_selected"]
        assert row.n_selected == keep.sum()
        assert row.n_navigation_continuity_rejected_pings == 0
        assert int((~keep & points.r3_retained).sum()) == proposal.n_r3_soundings_removed
        before_cells = pd.Index(points.loc[points.r3_retained, "cell"].unique())
        after_cells = pd.Index(points.loc[points.r3_retained & keep, "cell"].unique())
        assert len(before_cells.difference(after_cells)) == proposal.n_file_cells_lost
        grid = pd.read_parquet(args.output / row.file_cells_path)
        grid["cell"] = encode_cell_key(grid.lon_bin.to_numpy(), grid.lat_bin.to_numpy())
        grid = grid.set_index("cell")
        expected_grid = points.loc[keep].groupby("cell").depth_m.agg(["size", "median"]).reindex(grid.index)
        assert len(grid) == points.loc[keep, "cell"].nunique()
        np.testing.assert_array_equal(grid.n_points_pass, expected_grid["size"])
        np.testing.assert_array_equal(grid.median_depth_m, expected_grid["median"])
        assert Path(row.reviewed_esf_path).is_relative_to(args.config_root.resolve())
        results.append(dict(cruise=key[0], filekey=key[1], n_selected=int(row.n_selected),
                            removed_decode_soundings=int((~keep).sum()),
                            removed_r3_retained_soundings=int(proposal.n_r3_soundings_removed),
                            n_cells=int(row.n_cells)))
    for key in excluded.set_index(["cruise", "filekey"]).index:
        assert actual.loc[key, "status"] == "excluded_cross_track_artifact"
    assert len(actual) == len(cases)
    parameters = json.loads((args.output / "run_parameters.json").read_text())
    assert parameters["swath_quality"]["navigation_window_seconds"] == 120
    assert set(file_rules.TABLES) <= parameters.keys()
    pd.DataFrame(results).to_csv(args.output / "edit_replay.tsv", sep="\t", index=False)
    print(json.dumps(dict(edit_files=len(results), excluded_files=len(excluded),
                          exact_t2_counts=True, resume_completed=True)), flush=True)


if __name__ == "__main__":
    main()
