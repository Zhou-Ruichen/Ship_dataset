"""Check ping version coverage, source-order joins, ESF and navigation speed."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from _common.mbsystem import read_ping_navigation
from ncei.swath import decode, pipeline, quality, versions
from ncei.swath.sources import Source


def source(name, fmt):
    return Source("T", Path("/raw/T") / name, Path("/raw/T"), Path("T") / name, 0, name, fmt, "", 1)


class StandardQualityTest(unittest.TestCase):
    def test_version_order_preserves_uncovered_records_and_separate_sonars(self):
        records = [
            source("em120/0001_20060126_053603_raw.all.mb56.gz", 56),
            source("em120/0001_20060126_053603.mb57.gz", 57),
            source("em120/0001_20060126_053603p.mb57.gz", 57),
            source("em300/0001_20060126_053603_raw.all.mb56.gz", 56),
        ]
        roles, groups = versions.scan_groups(records)
        scans = {record.filekey: versions.Scan(np.array(times), frozenset(), {}) for record, times in zip(
            records, [[10001, 30000, 50000], [10000, 30000], [10000], [10000]])}
        result = versions.select_versions(groups, roles, scans, interval_margin_us=0)
        self.assertEqual([roles[record.filekey].role for record in records],
                         ["raw", "processing_format", "edited", "raw"])
        self.assertEqual(result[records[0].filekey].tolist(), [0, 1])
        self.assertEqual(result[records[1].filekey].tolist(), [0])
        self.assertNotIn(records[3].filekey, result)

    def test_nested_edit_and_sonar_level_identity(self):
        records = [source("T.d055.22.mb41.gz", 41), source("T.d055.22.ed.mb43.gz", 43),
                   source("T.d055.22.ed.ed.mb41.gz", 41), source("T.d055.22.ed.ed.mb43.gz", 43)]
        self.assertEqual(len({versions.describe(item).group for item in records}), 1)
        self.assertEqual(sorted(records, key=lambda item: versions.describe(item).priority), records)
        raw = source("level_00/T_RAW_EM124/a.kmall.gz", 261)
        processed = source("level_01/T_PROCESSED_EM124_INKFISH/b_EM124.gsf.gz", 121)
        different = source("level_01/T_PROCESSED_EM302_OET/b_EM302.gsf.gz", 121)
        self.assertEqual(versions.describe(raw).group, versions.describe(processed).group)
        self.assertNotEqual(versions.describe(raw).group, versions.describe(different).group)
        self.assertEqual(versions.describe(source("0001_20010827_224840pp.mb57.gz", 57)).role, "edited")

    def test_unlabelled_gsf_requires_evidence(self):
        raw, gsf = source("reson/T.XTF.mb84.gz", 84), source("reson/T.gsf.mb121.gz", 121)
        for tide, expected, loser in [(0.0, "conversion", gsf), (-0.83, "processed_evidence", raw)]:
            roles, groups = versions.scan_groups([raw, gsf])
            scans = {
                raw.filekey: versions.Scan(np.array([1234]), frozenset(), {}),
                gsf.filekey: versions.Scan(np.array([1234]), frozenset(), {
                    "gsf_tide_corrector_min_m": tide, "gsf_tide_corrector_max_m": tide,
                    "gsf_ignored_ping_headers": 0, "gsf_processing_parameters": [],
                }),
            }
            replaced = versions.select_versions(groups, roles, scans)
            self.assertEqual(roles[gsf.filekey].role, expected)
            self.assertEqual(replaced[loser.filekey].tolist(), [0])

    def test_same_stem_interval_retains_outside_pings_despite_time_offset(self):
        raw = source("reson/001.XTF.mb84.gz", 84)
        processed = source("reson/001_processed.gsf.gz", 121)
        roles, groups = versions.scan_groups([raw, processed])
        scans = {raw.filekey: versions.Scan(np.array([97_000_000, 99_800_000, 100_600_000, 102_000_000]), frozenset(), {}),
                 processed.filekey: versions.Scan(np.array([100_000_000, 100_400_000, 100_800_000]), frozenset(), {})}
        replaced = versions.select_versions(groups, roles, scans)
        self.assertEqual(replaced[raw.filekey].tolist(), [1, 2])
        pair, = scans[raw.filekey].metadata["version_pairs"]
        self.assertEqual((pair["n_covered_pings"], pair["n_outside_pings"]), (2, 2))
        self.assertEqual((pair["nearest_offset_min_us"], pair["nearest_offset_max_us"]), (-1_200_000, 3_000_000))

    def test_different_stems_on_documented_sonar_match_to_one_millisecond(self):
        raw = source("level_00/T_RAW_EM302/raw.all.gz", 58)
        processed = source("level_01/T_PROCESSED_EM302_OET/edited.gsf.gz", 121)
        roles, groups = versions.scan_groups([raw, processed])
        scans = {raw.filekey: versions.Scan(np.array([1001, 1999, 2000, 8000]), frozenset(), {}),
                 processed.filekey: versions.Scan(np.array([1000, 2000]), frozenset(), {})}
        self.assertEqual(versions.select_versions(groups, roles, scans)[raw.filekey].tolist(), [0, 2])

    def test_sonar_subdirectory_supports_time_matching_across_line_names(self):
        raw = source("reson8101/line_a.XTF.mb84.gz", 84)
        processed = source("reson8101/line_b_processed.gsf.gz", 121)
        unrelated = source("reson8150/line_a.XTF.mb84.gz", 84)
        roles, groups = versions.scan_groups([raw, processed, unrelated])
        scans = {item.filekey: versions.Scan(np.array([1_000_000]), frozenset(), {})
                 for item in (raw, processed, unrelated)}
        result = versions.select_versions(groups, roles, scans)
        self.assertEqual(result[raw.filekey].tolist(), [0])
        self.assertNotIn(unrelated.filekey, result)

    def test_partial_xtf_is_diagnostic_only(self):
        raw = source("reson8101/line.XTF.mb84.gz", 84)
        navigation = pd.DataFrame(dict(epoch_us=[1_000_000], ping_navigation_record_index=[0],
                                       ping_lon=[10.], ping_lat=[20.], valid_ping_navigation=[True]))
        frame = pd.DataFrame(dict(lon=[10.], lat=[20.], depth_raw=[30.], native_quality_state=["good"],
                                  ping_navigation_record_index=[0], valid_ping_navigation=[True]))
        frame.attrs.update(n_source_pings=1, n_xtf_bathymetry_packets=2, n_xtf_listed_navigation_pings=1,
                           n_xtf_invalid_time_pings=0, navigation=navigation)
        gsf = source("reson8101/line.gsf.mb121.gz", 121)
        roles, groups = versions.scan_groups([raw, gsf])
        scans = {raw.filekey: versions.Scan(np.array([1_000_000]), frozenset(), {}, complete=False),
                 gsf.filekey: versions.Scan(np.array([1_000_000]), frozenset(), {})}
        self.assertEqual(versions.select_versions(groups, roles, scans), {})
        with TemporaryDirectory() as name, patch.object(pipeline, "decode", return_value=frame):
            output = Path(name)
            [row], summary = pipeline.process_cruise("T", [raw], output, {}, 1)
            self.assertEqual((row["status"], row["n_source_pings"], row["n_version_adopted_pings"]),
                             ("decoded_partial", 1, 0))
            self.assertEqual((row["n_partial_decoding_rejected_selected_beams"], row["n_selected"]), (1, 0))
            self.assertEqual((summary["status"], summary["n_source_pings"], summary["n_cells"]),
                             ("decoded_partial", 0, 0))
            self.assertFalse(list(output.rglob("*.parquet")))

    def test_duplicate_records_and_nonfinite_u0(self):
        with TemporaryDirectory() as name:
            root = Path(name)
            navigation_path = root / "nav"
            navigation_path.write_text(
                "1.000001\t1\t10\t20\t30\t0\n" * 3 + "1.000001\t1\t11\t20\t30\t0\n")
            navigation = read_ping_navigation(navigation_path, include_listing_values=True).to_pandas()
            all_path = root / "all"
            all_path.write_text(
                "1.000001\t1\t0\t10\t20\t100\t0\t5\n"
                "1.000001\t1\t1\t10\t20\t100\t0\t0\n"
                "1.000001\t1\t0\t10\t20\t100\t0\t0\n"
                "1.000001\t1\t1\t10\t20\t   -nan\t0\t0\n"
                "1.000001\t1\t0\t10\t20\t100\t0\t0\n"
                "1.000001\t1\t1\t10\t20\t   -nan\t0\t0\n"
                "1.000001\t1\t0\t10\t20\t100\t0\t0\n"
                "1.000001\t1\t1\t10\t20\t   -nan\t0\t0\n")
            all_beams = decode.read_beams(all_path, include_flag=True)
            good = all_beams.loc[all_beams.mbio_flag.eq(0)].drop(columns="mbio_flag")
            frame = decode.join_beams(all_beams, good, navigation)
            self.assertEqual(frame.ping_navigation_record_index.tolist(), [0, 0, 1, 1, 2, 2, 3, 3])
            self.assertEqual(frame.native_quality_state.tolist(),
                             ["flagged", "good", "good", "null", "good", "null", "good", "null"])
            self.assertEqual(decode.duplicate_ping_indices(all_beams, good, frame, navigation), {2})

    def test_esf_modes_flags_restoration_and_time_multiplicity(self):
        navigation = pd.DataFrame(dict(epoch_us=[1_000_001, 1_000_001], ping_navigation_record_index=[0, 1],
                                       esf_ping_multiplicity=[0, 1]))
        beams = pd.DataFrame(dict(ping_navigation_record_index=[0, 0, 1, 1],
                                  beam_index=[0, 1, 0, 1], depth_raw=[80., 90., 80., np.nan],
                                  mbio_flag=[0, 5, 0, 1]))
        good = np.array([True, False, True, False])
        with TemporaryDirectory() as name:
            path = Path(name) / "input.esf"
            path.write_bytes(b"ESFVERSION03\nESF Mode: 0".ljust(1024, b"\0") +
                             quality.ESF_RECORD.pack(1.000001, 0, 4) +
                             quality.ESF_RECORD.pack(1.000001, 1, 2) +
                             quality.ESF_RECORD.pack(1.000001, quality.ESF_MULTIPLICITY, 3))
            edits = quality.read_esf(path)
            self.assertEqual(quality.apply_edits(beams, navigation, good, edits).tolist(), [False, True, False, False])
            path.write_bytes(quality.ESF_RECORD.pack(1.0, 0, 1))
            self.assertEqual(quality.apply_edits(beams, navigation, good, quality.read_esf(path)).tolist(),
                             [False, False, True, False])

    def test_esf_does_not_restore_a_slot_with_nonfinite_u0_depth(self):
        navigation = pd.DataFrame(dict(epoch_us=[1_000_000], ping_navigation_record_index=[0],
                                       esf_ping_multiplicity=[0]))
        beams = pd.DataFrame(dict(ping_navigation_record_index=[0], beam_index=[0], depth_raw=[80.], mbio_flag=[0]))
        edits = quality.Edits(0, 0.0011, {(1.0, 0): [(0, 2)]})
        self.assertEqual(quality.apply_edits(beams, navigation, np.array([False]), edits).tolist(), [False])

    def test_xtf_degree_header_and_complete_bathymetry_packet_count(self):
        with TemporaryDirectory() as name:
            path = Path(name) / "line.XTF.mb84"
            header = bytearray(decode.XTF_HEADER_BYTES)
            header[0], header[164] = 123, 3
            packets = [decode.XTF_PACKET.pack(0xFACE, kind, 0, 0, 0, 0, 32) +
                       bytes(32 - decode.XTF_PACKET.size) for kind in (3, 2, 2, 107)]
            path.write_bytes(header + b"".join(packets))
            self.assertEqual(decode.xtf_navigation_units(path), 3)
            self.assertEqual(decode.xtf_bathymetry_packets(path), 2)
            path.write_bytes(path.read_bytes()[:-1])
            with self.assertRaisesRegex(ValueError, "invalid XTF packet length"):
                decode.xtf_bathymetry_packets(path)

    def test_south_pole_navigation_is_invalid(self):
        with TemporaryDirectory() as name:
            path = Path(name) / "nav"
            path.write_text("100.000000\t1\t-150\t-90\t3000\t0\n"
                            "101.000000\t2\t-150\t-60\t3000\t0\n")
            navigation = read_ping_navigation(path).to_pandas()
            self.assertEqual(navigation.ping_navigation_reason.tolist(), ["south_pole_navigation", "valid"])
            self.assertEqual(navigation.valid_ping_navigation.tolist(), [False, True])

    def test_invalid_xtf_source_time_preserves_record_order_without_adopting_it(self):
        with TemporaryDirectory() as name:
            path = Path(name) / "nav"
            path.write_text("100.000000\t1\t10\t20\t30\t0\n-0.208000\t2\t10\t20\t30\t0\n"
                            "101.000000\t3\t10\t20\t30\t0\n")
            with self.assertRaisesRegex(ValueError, "invalid ping M"):
                read_ping_navigation(path)
            navigation = read_ping_navigation(path, retain_negative_times=True).to_pandas()
            self.assertEqual(navigation.ping_navigation_reason.tolist(), ["valid", "invalid_source_time", "valid"])
            raw = source("reson8101/line.XTF.mb84.gz", 84)
            processed = source("reson8101/line_processed.gsf.gz", 121)
            roles, groups = versions.scan_groups([raw, processed])
            scans = {raw.filekey: versions.Scan(navigation.epoch_us.to_numpy(), frozenset(), {}),
                     processed.filekey: versions.Scan(np.array([101_000_000]), frozenset(), {})}
            result = versions.select_versions(groups, roles, scans, interval_margin_us=0)
            self.assertEqual(result[raw.filekey].tolist(), [2])

    def test_navigation_speed_antimeridian_invalid_and_repeated_fixes(self):
        nav = pd.DataFrame(dict(epoch_us=[0, 40_000_000, 40_000_000, 41_000_000, 42_000_000, 43_000_000],
                                ping_lon=[179.999, -179.999, -179.999, 0, 1, 1.0002],
                                ping_lat=[-50., -50., -50., 0., 1., 1.],
                                valid_ping_navigation=[True, True, True, False, True, True]))
        rejected, stats = quality.navigation_speed(nav, 40.)
        self.assertEqual(rejected.tolist(), [False, False, False, False, False, True])
        self.assertEqual(stats["n_navigation_speed_pairs"], 2)
        self.assertGreater(stats["navigation_speed_max_kmh"], 79.)

    def test_mbclean_options_reject_input_and_format_overrides(self):
        quality.mbclean_options(("-B5/20", "--depth-range=5/20", "-Z", "-V"))
        for option in ("-I/path", "-B5/20 -I/path", "--in=/path", "-F-1", "--format=-1", "--"):
            with self.subTest(option=option), self.assertRaises(ValueError):
                quality.mbclean_options((option,))
