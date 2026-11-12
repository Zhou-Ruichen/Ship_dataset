"""Decode short source prefixes and check targeted swath reruns."""

from __future__ import annotations

import gzip
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from ncei.swath import census, cli, decode, exclusions, pipeline, selection, sources

FIXTURES = Path(__file__).parent / "fixtures/swath"


class SwathFormatDecodeTest(unittest.TestCase):
    def check_sample(self, fmt, counts, ping_count, start_us, depth_range):
        if not (decode.ENVIRONMENT / "build/mbsystem/src/utilities/mblist").is_file():
            self.skipTest("requires the retained MB-System environment")
        path = FIXTURES / f"sample.mb{fmt}.gz"
        record = sources.Source("TEST", path, FIXTURES, Path("TEST") / path.name,
                                0, str(fmt), fmt, "short source prefix", path.stat().st_size)
        with tempfile.TemporaryDirectory() as name:
            frame = decode.decode(record, Path(name))
        self.assertTrue(record.supported)
        self.assertEqual(frame.native_quality_state.value_counts().to_dict(), counts)
        self.assertEqual(frame.attrs["n_source_pings"], ping_count)
        self.assertEqual(frame.attrs["ping_time_start_us"], start_us)
        self.assertEqual(frame.attrs["n_invalid_navigation_pings"], 0)
        self.assertEqual(frame.groupby("parser_ping_index").size().nunique(), 1)
        np.testing.assert_allclose([frame.depth_raw.min(), frame.depth_raw.max()], depth_range, rtol=0, atol=1e-4)
        _, selected = selection.grid_candidates(frame, set())
        self.assertEqual(selected["positive"]["n_selected"], counts["good"])

    def test_mb43(self):
        self.check_sample(43, {"good": 287, "null": 137, "flagged": 29}, 3, 869524017564000, [349.23, 390.66])

    def test_mb56(self):
        self.check_sample(56, {"good": 12, "null": 370}, 2, 1146131792163000, [587.09, 736.61])

    def test_mb59(self):
        self.check_sample(59, {"good": 817, "flagged": 47}, 2, 1379430074602000, [2072.3269, 2334.9263])

    def test_mb94(self):
        self.check_sample(94, {"good": 121, "null": 29, "flagged": 1}, 1, 1215542106081977, [4484.5761, 4647.8491])

    def test_mb183(self):
        self.check_sample(183, {"good": 138, "null": 2}, 1, 1086528593555000, [636.743, 794.5769])

    def test_mb261(self):
        self.check_sample(261, {"good": 1472, "null": 125, "flagged": 3}, 2, 1626144175037237, [4625.8999, 4777.2622])

    def test_new_filename_suffixes_and_mislabeled_mb43(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            for suffix, fmt in {".kmall": 261, ".gsf": 121, ".rec": 41}.items():
                for compressed in ("", ".gz"):
                    with self.subTest(suffix=suffix, compressed=compressed):
                        path = root / f"survey{suffix}{compressed}"
                        self.assertTrue(sources.is_swath_file(path))
                        self.assertEqual(sources.format_of(path)[0], fmt)
            for suffix in (".d03.gz", ".xyz.gz"):
                path = root / f"survey{suffix}"
                path.write_bytes(gzip.compress(b"\x00" * 40))
                self.assertIsNone(sources.format_of(path)[0])
            directory = root / "raw/TEST"
            directory.mkdir(parents=True)
            path = directory / "source.mb43.gz"
            path.write_bytes(gzip.compress(b"SB2100DR\r\nrest"))
            self.assertEqual(sources.format_of(path)[0], 41)
            history = root / "history/TEST"
            history.mkdir(parents=True)
            pd.DataFrame([dict(relpath="TEST/source.mb43.gz", filekey="stable",
                               file_ordinal=4, mb_format=43, format_note="historical")]).to_parquet(
                history / "extraction_manifest.parquet", index=False)
            record, = sources.discover("TEST", [(root / "raw", directory)], root / "history")
            self.assertEqual((record.mb_format, record.filekey, record.file_ordinal), (41, "stable", 4))
            self.assertIn("SB2100RW", record.format_note)
            row, = census.census_rows("TEST", [record])
            self.assertIn("SB2100RW", row["format_correction"])

    def test_census_explains_excluded_formats(self):
        for fmt in (162, 163, 201, 51):
            record = sources.Source("TEST", Path("input"), Path("."), Path("input"), 0, "key", fmt, "", 1)
            row, = census.census_rows("TEST", [record])
            self.assertFalse(row["supported"])
            self.assertEqual(row["unsupported_reason"], sources.UNSUPPORTED_REASONS[fmt])

    def test_mbio_null_flagged_and_unknown_do_not_depend_on_depth_nan(self):
        frame = pd.DataFrame([
            ["1", 1, i, 134., 38., np.nan if flag in (1, -127) else 2500., 0., flag]
            for i, flag in enumerate((0, 1, 5, -127, 3, 64, 9))
        ], columns=[*decode.BEAM_COLUMNS, "mbio_flag"])
        navigation = pd.DataFrame(dict(
            epoch_us=[1_000_000], native_ping_counter=[1], ping_navigation_record_index=[0],
            ping_lon=[134.], ping_lat=[38.], valid_ping_navigation=[True], ping_navigation_reason=["valid"],
        ))
        good = frame.iloc[[0, 5]].drop(columns="mbio_flag")
        joined = decode.join_beams(frame, good, navigation)
        self.assertEqual(joined.native_quality_state.tolist(),
                         ["good", "null", "flagged", "flagged", "unknown", "good", "flagged"])

    def test_gzip_integrity_decides_whether_the_cruise_can_complete(self):
        for matches in (True, False):
            with self.subTest(matches=matches), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                directory = root / "raw/TEST"
                directory.mkdir(parents=True)
                path = directory / "bad.mb43.gz"
                path.write_bytes(b"invalid gzip fixture")
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                ledger = root / "ledger.parquet"
                pd.DataFrame([dict(survey_id="TEST", channel="platforms_tree", status="ok",
                                   source_url="https://example.org/TEST/bad.mb43.gz",
                                   bytes=path.stat().st_size, sha256=digest if matches else "0" * 64)]).to_parquet(
                    ledger, index=False)
                bad = sources.Source("TEST", path, directory, Path("TEST/bad.mb43.gz"),
                                     0, "bad", 43, "", path.stat().st_size)
                good = sources.Source("TEST", directory / "good.mb43.gz", directory, Path("TEST/good.mb43.gz"),
                                      1, "good", 43, "", 1)
                frame = pd.DataFrame(dict(
                    lon=[134.], lat=[38.], depth_raw=[2500.], native_quality_state=["good"],
                    epoch_us=[1_000_000], native_ping_counter=[1], parser_ping_index=[0], beam_index=[0],
                    ping_navigation_record_index=[0], ping_lon=[134.], ping_lat=[38.],
                    valid_ping_navigation=[True], ping_navigation_reason=["valid"],
                ))
                frame.attrs.update(ping_time_start_us=1_000_000, ping_time_end_us=1_000_000,
                                   n_source_pings=1, n_invalid_navigation_pings=0)

                def mock_decode(record, _temp, _environment):
                    if record.filekey == "bad":
                        raise decode.GzipCorruptionError("invalid compressed data")
                    return frame

                output = root / "output"
                with patch.object(pipeline, "discover", return_value=[bad, good]), \
                        patch.object(pipeline, "decode", side_effect=mock_decode):
                    status = pipeline.run(output, ["TEST"], {"TEST": []}, {}, 1, False, ledger=ledger)
                self.assertEqual(status, int(not matches))
                summary, = pd.read_parquet(output / "cruises.parquet").to_dict("records")
                self.assertEqual(summary["n_source_gzip_corrupt"], int(matches))
                self.assertEqual(summary["n_download_mismatch"], int(not matches))
                self.assertEqual(summary["status"], "completed" if matches else "failed")
                self.assertEqual((output / "cells_1min/TEST.parquet").is_file(), matches)
                pending = pd.read_parquet(output / "download_mismatches.parquet")
                self.assertEqual(len(pending), int(not matches))
                files = pd.read_parquet(output / "files.parquet").set_index("filekey")
                self.assertEqual(files.loc["bad", "observed_sha256"], digest)
                self.assertIn("invalid compressed data", files.loc["bad", "error_detail"])
                self.assertEqual(files.loc["bad", "status"], "source_gzip_corrupt" if matches else "download_mismatch")

    def test_no_source_files_are_no_usable_files(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            self.assertEqual(pipeline.run(root, ["EMPTY"], {"EMPTY": []}, {}, 1, False), 0)
            row, = pd.read_parquet(root / "cruises.parquet").to_dict("records")
            self.assertEqual(row["status"], "no_usable_files")
            self.assertEqual(row["n_failed_files"], 0)
            self.assertFalse((root / "cells_1min/EMPTY.parquet").exists())

    def test_rerun_replaces_only_requested_cruise(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "_completed").mkdir()
            (root / "cells_1min").mkdir()
            for cruise in ("TARGET", "KEEP"):
                (root / "_completed" / cruise).write_text("completed")
                (root / "cells_1min" / f"{cruise}.parquet").write_bytes(b"original product")
            pd.DataFrame([dict(cruise=c, status="completed") for c in ("TARGET", "KEEP")]).to_parquet(
                root / "cruises.parquet", index=False)
            (root / "_checkpoints").mkdir()
            (root / "_checkpoints/KEEP.json").write_text("unrelated pending checkpoint")
            with patch.object(pipeline, "discover", return_value=[]):
                self.assertEqual(pipeline.run(root, ["TARGET"], {"TARGET": []}, {}, 1, True, rerun=True), 0)
            self.assertFalse((root / "_completed/TARGET").exists())
            self.assertFalse((root / "cells_1min/TARGET.parquet").exists())
            self.assertEqual((root / "cells_1min/KEEP.parquet").read_bytes(), b"original product")
            self.assertTrue((root / "_completed/KEEP").is_file())
            self.assertEqual((root / "_checkpoints/KEEP.json").read_text(), "unrelated pending checkpoint")
            summary = pd.read_parquet(root / "cruises.parquet").set_index("cruise")
            self.assertEqual(summary.loc["KEEP", "status"], "completed")
            self.assertEqual(summary.loc["TARGET", "status"], "no_usable_files")

    def test_rerun_cli_accepts_cruise_file_and_records_invocation(self):
        def write_sensitivity(path, _history):
            path.parent.mkdir(parents=True)
            path.write_bytes(b"fixture")

        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            output = root / "out"
            listing = root / "cruises.txt"
            listing.write_text("TARGET\nSECOND\n")
            common = ["run", "--data-root", str(root), "--raw-root", str(root / "raw"),
                      "--ledger", str(root / "ledger"), "--output-root", str(output), "--no-exclusions"]
            with patch.object(sources, "downloaded_cruises", return_value={"TARGET", "SECOND"}), \
                    patch.object(sources, "cruise_directories", return_value={}), \
                    patch.object(exclusions, "write_sensitivity", side_effect=write_sensitivity), \
                    patch.object(pipeline, "run", return_value=0) as run:
                self.assertEqual(cli.main([*common, "--cruises", "TARGET"]), 0)
                self.assertEqual(cli.main([*common, "--rerun-cruises", str(listing)]), 0)
                self.assertTrue(run.call_args.kwargs["rerun"])
                self.assertEqual(run.call_args.args[1], ["TARGET", "SECOND"])
                self.assertEqual(cli.main([*common, "--rerun-cruises", "SECOND"]), 0)
                self.assertEqual(run.call_args.args[1], ["SECOND"])
            calls = [json.loads(line) for line in (output / "run_invocations.jsonl").read_text().splitlines()]
            self.assertEqual(calls[0]["rerun_cruises"], [])
            self.assertEqual(calls[1]["rerun_cruises"], ["TARGET", "SECOND"])
            self.assertTrue(calls[1]["resume"])
            self.assertEqual(calls[2]["rerun_cruises"], ["SECOND"])

    def test_verified_mbsystem_transition_preserves_cruise_provenance(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            output = root / "output"
            roots = [root / "raw"]
            with patch.object(exclusions, "write_sensitivity", side_effect=lambda path, _: path.write_bytes(b"fixture")):
                output.mkdir()
                pipeline.prepare_run(output, roots, False, None, False, data_root=root)
            parameters = output / "run_parameters.json"
            old = json.loads(parameters.read_text())
            for key in ("mbsystem_environment", "mbsystem_validation", "mbsystem_changes"):
                old.pop(key)
            old["mbsystem_version"] = "5.8.3beta16"
            parameters.write_text(json.dumps(old))
            pd.DataFrame([{"cruise": "KEEP", "status": "completed"}]).to_parquet(output / "cruises.parquet", index=False)
            (output / "_checkpoints").mkdir()
            (output / "_checkpoints/OLD.json").write_text(
                json.dumps({"cruise": {"cruise": "OLD", "status": "completed"}, "files": []}))

            with self.assertRaisesRegex(ValueError, "processing parameters differ"):
                pipeline.prepare_run(output, [root / "changed"], True, None, False, data_root=root)
            self.assertEqual(json.loads(parameters.read_text()), old)
            for _ in range(2):
                pipeline.prepare_run(output, roots, True, None, False, data_root=root)
            saved = json.loads(parameters.read_text())
            change, = saved["mbsystem_changes"]
            self.assertEqual(change["previous_version"], "5.8.3beta16")
            self.assertEqual(change["mbsystem_validation"], {
                "outputs_compared": 18, "outputs_identical": 18, "evidence_path": str(root / decode.ENVIRONMENT_EVIDENCE),
            })
            self.assertEqual(saved["mbsystem_version"], decode.MBSYSTEM_VERSION)
            with patch.object(pipeline, "FREE_BYTES_MIN", 0):
                self.assertEqual(pipeline.run(output, ["NEW"], {"NEW": []}, {}, 1, True, data_root=root), 0)
            rows = pd.read_parquet(output / "cruises.parquet").set_index("cruise")
            for cruise in ("KEEP", "OLD"):
                self.assertEqual(rows.loc[cruise, "mbsystem_version"], "5.8.3beta16")
                self.assertEqual(rows.loc[cruise, "mbsystem_environment"], str(root / decode.LEGACY_ENVIRONMENT_RELATIVE))
            self.assertEqual(rows.loc["NEW", "mbsystem_version"], decode.MBSYSTEM_VERSION)
            self.assertEqual(rows.loc["NEW", "mbsystem_environment"], str(root / decode.ENVIRONMENT_RELATIVE))


if __name__ == "__main__":
    unittest.main()
