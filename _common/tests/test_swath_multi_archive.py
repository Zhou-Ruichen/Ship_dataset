"""Check ledger integrity, exact file rules and survey-balanced QC."""

import gzip
import hashlib
import json
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from pandas.testing import assert_frame_equal

from ncei.swath import census, exclusions, file_rules, format_times, pipeline, qc_evidence, qc_products, sonars, sources, survey_groups


class MultiArchiveSwathTest(unittest.TestCase):
    def test_mgds_latest_record_integrity_license_and_unknown_format(self):
        with TemporaryDirectory() as name:
            root = Path(name)
            directory = root / "raw/T"
            directory.mkdir(parents=True)
            records = []
            for i, suffix in enumerate(("mb57", "mb999", "mb41", "gsf", "mb32")):
                path = directory / f"test.{suffix}.gz"
                payload = gzip.compress(b"sample")
                path.write_bytes(payload)
                records.append(dict(path=str(path), survey="T", data_uid=str(i), status="ok", bytes=len(payload),
                                    sha256=hashlib.sha256(payload).hexdigest(), source_url="data", license="CC BY"))
            records[2]["sha256"] = "0" * 64
            records.append({**records[3], "status": "failed"})
            Path(records[4]["path"]).unlink()
            ledger = root / "mgds.jsonl"
            ledger.write_text("".join(json.dumps(row) + "\n" for row in records) + '{"partial":')
            inputs = sources.mgds_sources(ledger, [root / "raw"], {"mgds:T"}, root)
            self.assertEqual([source.mb_format for source in inputs["mgds:T"]], [57, 999])
            self.assertEqual(inputs["mgds:T"][0].license, "CC BY")
            self.assertEqual(census.census_rows("mgds:T", inputs["mgds:T"])[1]["status"], "unsupported")

    def test_rules_apply_before_version_scan_and_resume_rejects_modified_rules(self):
        with TemporaryDirectory() as name:
            root = Path(name)
            dispositions = root / "dispositions.tsv"
            dispositions.write_text("cruise\tfilekey\tdisposition\treason\nT\ta\texcluded\tbad decode\n")
            overrides = root / "overrides.tsv"
            overrides.write_text("cruise\tfilekey\tmb_format\treason\nT\tb\t56\tlegacy datagram\nX\ta\t56\tother cruise\n")
            paths = {"file_dispositions": dispositions, "format_overrides": overrides}
            tables, metadata = file_rules.load(paths)
            input_sources = [sources.Source("T", root / f"{key}.all", root, Path(f"T/{key}.all"),
                                            i, key, 58, "raw", 8) for i, key in enumerate(("a", "b"))]
            output = root / "output"
            output.mkdir()
            with patch.object(exclusions, "write_sensitivity", side_effect=lambda path, _: path.write_bytes(b"fixture")):
                pipeline.prepare_run(output, [root], False, None, False, data_root=root, rule_inputs=metadata)
            beams = pd.DataFrame(dict(lon=[10.], lat=[20.], depth_raw=[30.], epoch_us=[1_000_000],
                                      ping_navigation_record_index=[0], valid_ping_navigation=[True],
                                      native_quality_state=["good"]))
            beams.attrs["navigation"] = pd.DataFrame(dict(epoch_us=[1_000_000], ping_navigation_record_index=[0],
                                                         valid_ping_navigation=[True], ping_lon=[10.], ping_lat=[20.]))
            with patch.object(pipeline, "decode", return_value=beams) as decode:
                rows, summary = pipeline.process_cruise("T", file_rules.apply(input_sources, tables), output, {}, 1)
            decode.assert_called_once()
            self.assertEqual(decode.call_args.args[0].mb_format, 56)
            self.assertEqual([(row["status"], row["mb_format"], row["n_cells"]) for row in rows],
                             [("excluded", 58, 0), ("ok", 56, 1)])
            self.assertEqual(rows[0]["disposition_reason"], "bad decode")
            self.assertEqual(rows[1]["format_override_reason"], "legacy datagram")
            self.assertEqual((summary["status"], summary["n_cells"]), ("completed", 1))
            pipeline.prepare_run(output, [root], True, None, False, data_root=root, rule_inputs=metadata)
            overrides.write_text(overrides.read_text().replace("legacy datagram", "confirmed datagram"))
            _, updated = file_rules.load(paths)
            with self.assertRaisesRegex(ValueError, "processing parameters differ"):
                pipeline.prepare_run(output, [root], True, None, False, data_root=root, rule_inputs=updated)

    def test_sonar_identity_from_gsf_and_simrad_bathymetry_records(self):
        with TemporaryDirectory() as name:
            root = Path(name)
            gsf = root / "ping.gsf.gz"
            version = b"GSF-v03.09\0\0"
            ping = bytes(56) + bytes([135, 0, 0, 0])
            gsf.write_bytes(gzip.compress(struct.pack(">II", len(version), 1) + version
                                          + struct.pack(">II", len(ping), 2) + ping))
            self.assertEqual(sonars.identify_sonar(gsf, 121, gsf.name), "em122")
            all_file = root / "ping.mb57"
            all_file.write_bytes(struct.pack(">IBBH", 4, 2, 0x49, 300) + struct.pack(">IBBH", 4, 2, 0xE1, 120))
            self.assertEqual(sonars.identify_sonar(all_file, 57, all_file.name), "em120")

    def test_missing_projection_keeps_metric_xtf_failed_with_zero_cells(self):
        with TemporaryDirectory() as name:
            root = Path(name)
            path = root / "input.mb84"
            path.write_bytes(bytes([123]) + bytes(165))
            record = sources.Source("T", path, root, Path("T/input.mb84"), 0, "key", 84, "raw", 166)
            [row], summary = pipeline.process_cruise("T", [record], root / "run", {}, 1)
            self.assertEqual((row["status"], row["n_cells"], summary["status"], summary["n_cells"]),
                             ("failed", 0, "failed", 0))
            self.assertIn("input.mb84.prj", row["error_detail"])

    def test_groups_use_bytes_and_ship_sonar_time_and_prefer_processed_version(self):
        files = pd.DataFrame([
            ("A", "ncei", "the_ship", "em122", 1, 10, "raw", "a"),
            ("mgds:B", "mgds", "R/V The Ship", "em122", 5, 11, "edited", "b"),
            ("pangaea:1", "pangaea", None, None, 5, 11, "raw", "b"),
            ("C", "ncei", "the_ship", "em122", 20, 30, "raw", "c"),
            ("D", "ncei", "the_ship", "em122", 20, 30, "raw", "c"),
            ("mgds:E", "mgds", "the_ship", "em710", 5, 11, "raw", "e"),
        ], columns=["cruise", "archive", "ship", "sonar", "ping_time_start_us", "ping_time_end_us", "version_role", "sha256"])
        files = files.assign(status="ok", n_selected=1, n_cells=1, raw_bytes=10)
        cruises = files[["cruise", "status", "n_cells"]].assign(status="completed")
        groups = survey_groups.group_surveys(files, cruises).set_index("cruise")
        self.assertEqual(groups.loc[["A", "mgds:B", "pangaea:1"], "group_id"].tolist(), ["A"] * 3)
        self.assertEqual(groups.loc[["A", "mgds:B", "pangaea:1"], "adopted"].tolist(), [False, True, False])
        self.assertEqual(groups.loc["mgds:B", "match_basis"],
                         ["identical_sha256_and_bytes", "same_ship_sonar_and_overlapping_pings"])
        self.assertEqual(groups.loc[["C", "D", "mgds:E"], "group_id"].tolist(), ["C", "D", "mgds:E"])
        with TemporaryDirectory() as name:
            root = Path(name)
            cells_root = root / "cells_1min"
            cells_root.mkdir()
            for cruise in cruises.cruise:
                pd.DataFrame(dict(lon_bin=[50], lat_bin=[50], median_depth_m=[100.], n_points_pass=[1])).to_parquet(
                    cells_root / f"{cruise}.parquet")
            groups["group_code"] = pd.factorize(groups.group_id)[0]
            cells, _, names = qc_products.read_swath(root, file_cells=False, survey_groups=groups)
            self.assertEqual(set(names), {"mgds:B", "C", "D", "mgds:E"})
            self.assertTrue(qc_evidence.cross_cruise_residuals(cells, 1, file_cells=False).n_other_groups.eq(3).all())

    def test_stray_timestamp_does_not_make_a_continuous_survey_interval(self):
        day = format_times.DAY_US
        times = np.array([3, 380 * day, 380 * day + 10])
        intervals = format_times.ping_intervals(times)
        self.assertEqual(intervals, [[3, 3], [380 * day, 380 * day + 10]])
        files = pd.DataFrame(dict(cruise=["A", "mgds:B"], archive=["ncei", "mgds"], ship="Ship",
                                  sonar="em122", sha256=["a", "b"], raw_bytes=10,
                                  ping_time_start_us=[3, 90 * day], ping_time_end_us=[380 * day+10, 90 * day+20]))
        self.assertEqual(list(survey_groups.edges(files)), [])
        files["ping_intervals_us"] = [intervals, None]
        self.assertEqual(list(survey_groups.edges(files)), [])
        files.loc[1, ["ping_time_start_us", "ping_time_end_us"]] = [380 * day, 380 * day + 10]
        left, right, reason = next(survey_groups.edges(files))
        self.assertEqual({left, right}, {"A", "mgds:B"})
        self.assertEqual(reason, "same_ship_sonar_and_overlapping_pings")

    def test_group_votes_preserve_ncei_and_omit_other_ids_of_target_survey(self):
        cells = pd.DataFrame(dict(cruise=[0, 0, 1, 2, 3], cell=1, depth_m=[100., 110., 130., 200., 400.],
                                  iqr_depth_m=[2., 4., 6., 8., 10.]))
        for file_cells, data in ((True, cells), (False, cells.drop_duplicates(["cell", "cruise"]))):
            expected = qc_evidence.cross_cruise_residuals(data, 2, file_cells=file_cells, include_cell_iqr=True)
            grouped = data.assign(survey_group=data.cruise + 10)
            assert_frame_equal(expected, qc_evidence.cross_cruise_residuals(
                grouped, 2, file_cells=file_cells, include_cell_iqr=True,
            ))
            grouped.loc[grouped.cruise.eq(1), "survey_group"] = 10
            result = qc_evidence.cross_cruise_residuals(grouped, 2, file_cells=file_cells)
            self.assertEqual((result.loc[0, "loo_reference_m"], result.loc[0, "n_other_groups"]), (300., 2))
