"""Compare the controlled profile with the original D4 and T2 evidence tables."""

import argparse
import json
from pathlib import Path

import pandas as pd
from pandas.testing import assert_frame_equal

from ncei.swath import exclusions, file_rules, quality


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config-root", type=Path, required=True)
    ap.add_argument("--d4-root", type=Path, required=True)
    ap.add_argument("--t2-root", type=Path, required=True)
    ap.add_argument("--data-root", type=Path, required=True)
    ap.add_argument("--frozen-root", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--scratch", type=Path, required=True)
    args = ap.parse_args()
    profile = file_rules.load_profile(args.config_root / "r4_processing.json")
    tables, _ = file_rules.load({name: profile[name] for name in file_rules.TABLES})
    dispositions = pd.read_csv(profile["file_dispositions"], sep="\t")
    identity = ["cruise", "filekey"]
    fields = [*identity, "file_ordinal", "relpath", "raw_bytes", "disposition", "reason"]
    count = 0
    for path in sorted(args.d4_root.glob("decode_file_isolations/*/*/file_dispositions.tsv")):
        rows = pd.read_csv(path, sep="\t")
        rows = rows.loc[rows.disposition.str.startswith("excluded")].assign(cruise=path.parent.name)
        expected = rows[fields].sort_values(identity).reset_index(drop=True)
        actual = dispositions.merge(rows[identity], on=identity, validate="one_to_one")[fields]
        assert_frame_equal(actual.sort_values(identity).reset_index(drop=True), expected)
        count += len(expected)
    overrides = pd.read_csv(profile["format_overrides"], sep="\t")
    legacy = pd.read_parquet(args.d4_root / "all_format_scan/zero_ping_files.parquet")
    joined = overrides.merge(legacy, on=identity, validate="one_to_one", suffixes=("", "_source"))
    assert len(joined) == len(overrides) == 122
    assert joined.datagram_class.eq("legacy_D").all() and joined.mb_format.eq(56).all()
    for field in ("relpath", "raw_bytes", "file_ordinal"):
        if f"{field}_source" in joined:
            assert joined[field].equals(joined[f"{field}_source"])
    proposed = pd.read_csv(args.t2_root / "proposed_file_exclusions.tsv", sep="\t")
    frozen_files = pd.read_parquet(args.t2_root / "frozen_mb183_files.parquet")
    actual = dispositions.merge(proposed[identity], on=identity, validate="one_to_one")
    expected = frozen_files.merge(proposed[identity], on=identity, validate="one_to_one")
    fields = [*identity, "file_ordinal", "relpath", "raw_bytes"]
    assert_frame_equal(actual[fields].sort_values(identity).reset_index(drop=True),
                       expected[fields].sort_values(identity).reset_index(drop=True))
    edits = pd.read_csv(args.config_root / "r4_beam_edits.tsv", sep="\t")
    proposed_edits = pd.read_csv(args.t2_root / "proposed_beam_edits.tsv", sep="\t").set_index(identity)
    for row in edits.itertuples(index=False):
        esf = tables["beam_edits"][(row.cruise, row.filekey)]
        assert esf.read_bytes() == Path(proposed_edits.loc[(row.cruise, row.filekey), "esf"]).read_bytes()
        assert esf.stat().st_size == row.bytes
        assert sum(map(len, quality.read_esf(esf).events.values())) == row.n_edits
    frozen = pd.read_parquet(args.frozen_root / exclusions.EXCLUSION_TABLE)
    proposed_pings = pd.read_csv(args.t2_root / "proposed_ping_exclusions.tsv", sep="\t")
    expected = pd.concat([frozen, proposed_pings[exclusions.PING_KEYS]], ignore_index=True)
    actual = pd.read_csv(profile["exclude_pings"], sep="\t")
    assert_frame_equal(actual.sort_values(exclusions.PING_KEYS).reset_index(drop=True),
                       expected.sort_values(exclusions.PING_KEYS).reset_index(drop=True))
    default = args.scratch / "default_ping_check.parquet"
    exclusions.write_default(default, args.data_root / "ncei/derived/processing_revision_20261025/swath")
    assert_frame_equal(pd.read_parquet(default).sort_values(exclusions.PING_KEYS).reset_index(drop=True),
                       frozen.sort_values(exclusions.PING_KEYS).reset_index(drop=True))
    default.unlink()
    result = dict(d4_isolations_identical=count, format_overrides_identical=len(overrides),
                  t2_file_exclusions_identical=len(proposed),
                  standard_edit_pairs_identical=len(edits), esf_bytes=int(edits.bytes.sum()),
                  ping_exclusions_identical=len(actual), default_frozen_ping_keys_identical=len(frozen))
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
