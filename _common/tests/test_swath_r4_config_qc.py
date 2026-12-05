"""Exercise declarative sounding edits, local navigation and joint TVU references."""

import hashlib
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from _common.cells import encode_cell_key
from ncei.swath import cli, exclusions, file_rules, pipeline, qc, qc_products, quality, sources


class R4ConfigQCTest(unittest.TestCase):
    def test_controlled_profile_loads_all_standard_edits_and_ping_keys(self):
        config = Path(file_rules.__file__).with_name("config")
        profile = file_rules.load_profile(config / "r4_processing.json")
        tables, metadata = file_rules.load({name: profile[name] for name in file_rules.TABLES})
        self.assertEqual(len(tables["beam_edits"]), 8)
        self.assertEqual(sum(map(len, exclusions.load(profile["exclude_pings"]).values())), 26)
        self.assertEqual(set(metadata), set(file_rules.TABLES))
        for path in tables["beam_edits"].values():
            self.assertTrue(quality.read_esf(path).events)

    def test_reviewed_esf_applies_to_processed_source_without_archive_sidecars(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            esf, par, index = root / "input.esf", root / "input.par", root / "edits.tsv"
            esf.write_bytes(struct.pack(">dii", 100.0, 0, 1))
            par.write_text("# MB-System processing parameters\n#\nEDITSAVEMODE 1\nEDITSAVEFILE input.esf\n")
            pd.DataFrame([dict(cruise="T", filekey="k", esf=esf.name, par=par.name,
                               sha256=hashlib.sha256(esf.read_bytes()).hexdigest(), reason="reviewed beam")]).to_csv(
                index, sep="\t", index=False,
            )
            tables, metadata = file_rules.load({"beam_edits": index})
            source = sources.Source("T", root / "input.mb183", root, Path("input.mb183"),
                                    0, "k", 183, "fixture", 0)
            source = file_rules.apply([source], tables)[0]
            beams = pd.DataFrame(dict(lon=[10., 10.], lat=[20., 20.], depth_raw=[1000., 1000.],
                                      epoch_us=[100_000_000] * 2, native_ping_counter=[1, 1],
                                      ping_navigation_record_index=[0, 0], beam_index=[0, 1], mbio_flag=[0, 0],
                                      native_quality_state=["good", "good"], valid_ping_navigation=[True, True]))
            beams.attrs["n_source_pings"] = 1
            beams.attrs["navigation"] = pd.DataFrame(dict(
                epoch_us=[100_000_000], ping_navigation_record_index=[0], ping_lon=[10.], ping_lat=[20.],
                valid_ping_navigation=[True], esf_ping_multiplicity=[0],
            ))
            with patch.object(pipeline, "decode", return_value=beams):
                result = pipeline.process_file((source, "edited", np.array([], dtype=int), None),
                                               temp=root, environment=root, invalid_pings={},
                                               options=quality.QualityOptions(archive_esf=False))
            self.assertEqual(result["status"], "ok", result["error_detail"])
            self.assertEqual(result["positive"]["n_selected"], 1)
            self.assertEqual(result["reviewed_esf_path"], str(esf))
            esf.write_bytes(struct.pack(">dii", 100.0, 1, 1))
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                file_rules.load({"beam_edits": index})

    def test_cli_profile_and_explicit_overrides_reach_run_and_resume_record(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            profile = root / "profile.json"
            profile.write_text(json.dumps(dict(navigation_window_seconds=120,
                                               navigation_position_tolerance_km=100)))
            source = sources.Source("T", root / "input.mb183", root, Path("input.mb183"),
                                    0, "k", 183, "fixture", 0)
            with patch.dict(sources.READERS, ncei=lambda *args: {"T": [source]}), \
                    patch.object(pipeline, "prepare_run", return_value={}) as prepare, \
                    patch.object(pipeline, "record_invocation"), patch.object(pipeline, "run", return_value=0) as run:
                status = cli.main(["run", "--data-root", str(root), "--output-root", str(root / "output"),
                                   "--cruises", "T", "--processing-config", str(profile), "--no-exclusions",
                                   "--navigation-position-tolerance-km=80"])
            self.assertEqual(status, 0)
            options = run.call_args.kwargs["options"]
            self.assertEqual(options.navigation_window_seconds, 120)
            self.assertEqual(options.navigation_position_tolerance_km, 80)
            self.assertEqual(prepare.call_args.kwargs["options"], options)

    def test_navigation_bridges_invalid_fixes_and_rejects_a_displaced_cluster(self):
        size = 200
        lat = np.full(size, 80.)
        valid = np.ones(size, dtype=bool)
        lat[95:102] = -10.
        valid[[94, 102]] = False
        nav = pd.DataFrame(dict(epoch_us=np.arange(size, dtype="int64") * 1_000_000,
                                ping_lon=np.full(size, 179.99), ping_lat=lat, valid_ping_navigation=valid))
        old, _ = quality.navigation_speed(nav, 100)
        self.assertFalse(old[95])
        rejected = quality.navigation_continuity(nav, 100, 120, 100)
        self.assertEqual(np.flatnonzero(rejected).tolist(), list(range(95, 102)))
        self.assertFalse(quality.navigation_continuity(nav, 100, 0, 100).any())
        self.assertFalse(quality.navigation_continuity(nav, 0, 120, 100).any())

    def test_navigation_preserves_polar_dateline_and_long_tracks(self):
        times = np.arange(600, dtype="int64") * 1_000_000
        longitude = (np.linspace(179.9, 180.1, len(times)) + 180) % 360 - 180
        for latitude in (-89., 80., 89.):
            nav = pd.DataFrame(dict(epoch_us=times, ping_lon=longitude, ping_lat=latitude,
                                    valid_ping_navigation=True))
            self.assertFalse(quality.navigation_continuity(nav, 100, 120, 100).any())
        nav = pd.DataFrame(dict(epoch_us=np.arange(2000, dtype="int64") * 60_000_000,
                                ping_lon=0., ping_lat=np.linspace(60, 67, 2000), valid_ping_navigation=True))
        self.assertFalse(quality.navigation_continuity(nav, 100, 120, 100).any())
        self.assertFalse(quality.navigation_continuity(nav.iloc[:0], 100, 120, 100).any())

    def test_joint_archives_exclude_doubled_depth_with_one_vote_per_survey(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            cell = encode_cell_key(np.arange(25), np.full(25, 8000)).astype("int32")
            paths = []
            for archive, depth in (("jamstec:ref", 1000.), ("mgds:ref", 1002.), ("pangaea:ref", 998.)):
                path = root / (archive.replace(":", "_") + ".parquet")
                pd.DataFrame(dict(cell=cell, cruise_id=archive, depth_m=depth, sigma_m=1.)).to_parquet(path)
                paths.append(path)
            groups = pd.DataFrame(dict(
                group_code=[0, 1, 1, 2], adopted=[True, True, False, True],
            ), index=["target", "jamstec:ref", "mgds:ref", "pangaea:ref"])
            reference = qc_products.read_external_cruises(paths, pd.Index(["target"]), groups)
            self.assertEqual(reference.cruise.nunique(), 2)
            self.assertEqual(reference.survey_group.nunique(), 2)
            cells = pd.DataFrame(dict(unit=0, cruise=0, survey_group=0, cell=cell,
                                      depth_m=2000., n_points=100, iqr_depth_m=1.))
            independent = pd.DataFrame(dict(cell=cell, jamstec_reference_m=1000.))
            config = json.loads(qc.DEFAULT_CONFIG.read_text())
            decisions, overlap, _ = qc.evaluate_round(cells, independent, config, file_cells=True,
                                                      external_cruises=reference)
            self.assertEqual(decisions.loc[0, "tvu_action"], "exclude")
            self.assertTrue(overlap.n_other_groups.eq(2).all())
            self.assertTrue(overlap.loo_reference_m.eq(999.).all())
            self.assertTrue(overlap.loo_inconsistent.all())
            with self.assertRaisesRegex(ValueError, "unique per cell"):
                qc_products.read_external_cruises([paths[0], paths[0]], pd.Index(["target"]))
