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

from _common.io_manifest import primary_checkout
from ncei.swath import census, cli, decode, exclusions, pipeline, selection, sources

FIXTURES = Path(__file__).parent / "fixtures/swath"


class SwathFormatDecodeTest(unittest.TestCase):
    def check_sample(self, fmt, counts, ping_count, start_us, depth_range):
        environment = decode.ENVIRONMENT
        mblist = "build/mbsystem/src/utilities/mblist"
        if not (environment / mblist).is_file() and (decode.ROOT / ".git").exists():
            environment = primary_checkout(decode.ROOT) / decode.ENVIRONMENT_RELATIVE
        if not (environment / mblist).is_file():
            self.skipTest("requires the retained MB-System environment")
        path = FIXTURES / f"sample.mb{fmt}.gz"
        record = sources.Source("TEST", path, FIXTURES, Path("TEST") / path.name,
                                0, str(fmt), fmt, "short source prefix", path.stat().st_size)
        with tempfile.TemporaryDirectory() as name:
            frame = decode.decode(record, Path(name), environment)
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
        self.check_sample(261, {"good": 1471, "null": 129}, 2, 1626144175037237, [4625.8999, 4756.0083])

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

    def test_pangaea_ledger_uses_doi_namespaced_source_keys(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            directory = root / "raw/123456"
            directory.mkdir(parents=True)
            old_all = b"\0\0\0\0\x02I\x78\0"
            file_contents = {"old survey.all": old_all, "modern.kmall": b"data",
                             "legacy.sda": b"data", "polar.s7k": b"data", "unlisted.all": b"data"}
            for filename, payload in file_contents.items():
                (directory / filename).write_bytes(payload)
            ledger = root / "ledger.jsonl"
            rows = [dict(survey_id="pangaea:123456", channel="pangaea", status="ok",
                         source_url=f"https://download.pangaea.de/dataset/123456/files/{filename.replace(' ', '%20')}",
                         bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())
                    for filename, payload in file_contents.items()
                    if filename != "unlisted.all"]
            rows.append(dict(survey_id="pangaea:123456", status="ok",
                             source_url="https://doi.pangaea.de/10.1594/PANGAEA.123456?format=textfile"))
            ledger.write_text("".join(json.dumps(row) + "\n" for row in rows))
            records = sources.pangaea_sources(ledger, [root / "raw"], set(), root)["pangaea:123456"]
            self.assertEqual({record.path.name: (record.mb_format, record.supported) for record in records},
                             {"old survey.all": (56, True), "modern.kmall": (261, True),
                              "legacy.sda": (181, False), "polar.s7k": (89, False)})
            self.assertEqual(records[0].relpath.parts[0], "pangaea:123456")
            self.assertNotEqual(records[0].filekey, sources.file_key(Path("123456") / records[0].path.name))
            self.assertEqual(cli.main(["census", "--archive", "pangaea", str(ledger), str(root / "raw"),
                                       "--output-root", str(root / "census")]), 0)
            census_result = pd.read_parquet(root / "census/census.parquet")
            self.assertEqual(census_result.cruise.unique().tolist(), ["pangaea:123456"])
            self.assertEqual(census_result.n_files.sum(), len(records))
            (directory / "modern.kmall").write_bytes(b"DATA")
            records = sources.pangaea_sources(ledger, [root / "raw"], set(), root)["pangaea:123456"]
            self.assertNotIn("modern.kmall", {record.path.name for record in records})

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
                good_path = directory / "good.mb43.gz"
                good_payload = gzip.compress(b"sample")
                good_path.write_bytes(good_payload)
                pd.DataFrame([
                    dict(survey_id="TEST", channel="platforms_tree", status="ok",
                         source_url=f"https://example.org/TEST/{name}", bytes=size, sha256=expected)
                    for name, size, expected in (
                        (path.name, path.stat().st_size, digest if matches else "0" * 64),
                        (good_path.name, len(good_payload), hashlib.sha256(good_payload).hexdigest()),
                    )
                ]).to_parquet(ledger, index=False)
                inputs = sources.ncei_sources(ledger, [root / "raw"], {"TEST"}, root / "history")
                bad = next(source for source in inputs["TEST"] if source.path == path)
                frame = pd.DataFrame(dict(
                    lon=[134.], lat=[38.], depth_raw=[2500.], native_quality_state=["good"],
                    epoch_us=[1_000_000], native_ping_counter=[1], parser_ping_index=[0], beam_index=[0],
                    ping_navigation_record_index=[0], ping_lon=[134.], ping_lat=[38.],
                    valid_ping_navigation=[True], ping_navigation_reason=["valid"],
                ))
                frame.attrs.update(ping_time_start_us=1_000_000, ping_time_end_us=1_000_000,
                                   n_source_pings=1, n_invalid_navigation_pings=0)

                def mock_decode(record, _temp, _environment, *, retain_navigation):
                    if record.filekey == bad.filekey:
                        raise decode.GzipCorruptionError("invalid compressed data")
                    decoded = frame.copy()
                    decoded.attrs["navigation"] = frame[["ping_navigation_record_index", "epoch_us", "ping_lon",
                                                        "ping_lat", "valid_ping_navigation"]]
                    return decoded

                output = root / "output"
                with patch.object(pipeline, "decode", side_effect=mock_decode):
                    status = pipeline.run(output, ["TEST"], inputs, {}, 1, False)
                self.assertEqual(status, int(not matches))
                summary, = pd.read_parquet(output / "cruises.parquet").to_dict("records")
                self.assertEqual(summary["n_source_gzip_corrupt"], int(matches))
                self.assertEqual(summary["n_download_mismatch"], int(not matches))
                self.assertEqual(summary["status"], "completed" if matches else "failed")
                self.assertEqual((output / "cells_1min/TEST.parquet").is_file(), matches)
                pending = pd.read_parquet(output / "download_mismatches.parquet")
                self.assertEqual(len(pending), int(not matches))
                files = pd.read_parquet(output / "files.parquet").set_index("filekey")
                self.assertEqual(files.loc[bad.filekey, "observed_sha256"], digest)
                self.assertIn("invalid compressed data" if matches else "differs from download record",
                              files.loc[bad.filekey, "error_detail"])
                self.assertEqual(files.loc[bad.filekey, "status"], "source_gzip_corrupt" if matches else "download_mismatch")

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
            with patch.dict(sources.READERS, ncei=lambda *_: {"TARGET": [], "SECOND": []}), \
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

    def test_resume_requires_same_mbsystem_environment(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            output = root / "output"
            roots = [root / "raw"]
            with patch.object(exclusions, "write_sensitivity", side_effect=lambda path, _: path.write_bytes(b"fixture")):
                output.mkdir()
                pipeline.prepare_run(output, roots, False, None, False, data_root=root, environment=root / "custom")
            parameters = output / "run_parameters.json"
            old = json.loads(parameters.read_text())
            with self.assertRaisesRegex(ValueError, "processing parameters differ"):
                pipeline.prepare_run(output, roots, True, None, False, data_root=root)
            self.assertEqual(json.loads(parameters.read_text()), old)
            pipeline.prepare_run(output, roots, True, None, False, data_root=root, environment=root / "custom")
            with patch.object(pipeline, "FREE_BYTES_MIN", 0):
                self.assertEqual(pipeline.run(output, ["NEW"], {"NEW": []}, {}, 1, True, data_root=root,
                                              environment=root / "custom"), 0)
            rows = pd.read_parquet(output / "cruises.parquet").set_index("cruise")
            self.assertEqual(rows.loc["NEW", "mbsystem_version"], "custom")
            self.assertEqual(rows.loc["NEW", "mbsystem_environment"], str(root / "custom"))

    def test_run_records_default_readfix_environment(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            output = root / "output"
            output.mkdir()
            with patch.object(exclusions, "write_sensitivity", side_effect=lambda path, _: path.write_bytes(b"fixture")):
                pipeline.prepare_run(output, [root / "raw"], False, None, False, data_root=root)
            parameters = json.loads((output / "run_parameters.json").read_text())
            version = "5.8.3beta16-1d9a52ce+48093946+readfix"
            self.assertEqual(parameters["mbsystem_version"], version)
            self.assertEqual(parameters["mbsystem_environment"],
                             str(root / "ncei/derived/mbsystem_environments" / version))


if __name__ == "__main__":
    unittest.main()
