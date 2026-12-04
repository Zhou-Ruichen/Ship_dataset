"""Select overlapping r3 source files without selecting on depth residual."""
from pathlib import Path
import json
import os

os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:8])
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

ROOT = Path("/mnt/data2/00-Data/ship")
OUT = Path("/mnt/data3/ship_work/swath_outer_beam_20261205")
SWATH = ROOT / "ncei/derived/swath_rebuild_20261120"
QC = ROOT / "ncei/derived/swath_qc_20261120_file_r3"
TARGETS = {
    56: ["KM0514", "KM0612", "NBP1107", "KRUS03RR"],
    57: ["SEAW03RR", "LPRS02RR"],
    58: ["AT20", "MGL0903", "RB-21-03", "KM2004"],
    59: ["RR1211", "TN300", "AT18-08"],
    121: ["HEN04-2", "SO268-3", "EX2307"],
    261: ["AT50-10", "AT43-02", "RR2214"],
    41: ["YK1999", "KN151L3", "KN173L01"],
    43: ["NBP9507", "NBP0007A", "NBP0201"],
    94: ["KN188-02", "KN218", "KN195-13"],
    183: ["EW0207", "EW0309", "EW0204"],
}


def choose(frame, limit, required=None):
    """Favor newly covered overlap cells, retaining entire selected files."""
    remaining = []
    for row in frame.itertuples(index=False):
        path = SWATH / "file_cells_1min" / row.cruise / f"{row.filekey}.parquet"
        cells = pd.read_parquet(path, columns=["lon_bin", "lat_bin"])
        keys = set((cells.lat_bin * 21601 + cells.lon_bin).tolist())
        if required is not None:
            keys &= required
        remaining.append((row, keys))
    selected, covered = [], set()
    while remaining and len(selected) < limit:
        j = max(range(len(remaining)), key=lambda i: len(remaining[i][1] - covered))
        row, keys = remaining.pop(j)
        if not keys - covered:
            break
        selected.append(row._asdict())
        covered |= keys
    return selected, covered


def main():
    columns = ["cruise", "filekey", "source_path", "relpath", "version_role",
               "mb_format", "n_selected", "n_cells", "n_rows",
               "n_version_replaced_pings", "ping_time_start_us",
               "n_archive_esf_removed_selected_beams",
               "n_archive_esf_restored_selected_beams", "raw_bytes", "file_ordinal",
               "archive_esf_path", "status", "file_cells_path", "format_note"]
    f = pd.read_parquet(SWATH / "files.parquet", columns=columns)
    a = pd.read_parquet(QC / "unit_actions.parquet", columns=[
        "cruise_id", "unit_id", "n_retained_cells", "loo_n_overlap",
        "loo_reference_median_m", "applied_action",
    ]).rename(columns={"cruise_id": "cruise", "unit_id": "filekey"})
    f = f.merge(a, on=["cruise", "filekey"])
    f = f[(f.n_retained_cells > 0) & (f.n_version_replaced_pings == 0)
          & f.n_selected.between(3000, 1500000) & (f.raw_bytes <= 150000000)
          & (f.loo_reference_median_m > 1000) & (f.loo_n_overlap >= 5)].copy()
    f["decade"] = pd.to_datetime(f.ping_time_start_us, unit="us").dt.year // 10 * 10
    f.to_parquet(OUT / "candidate_files.parquet", index=False)
    selected, keys = [], set()
    for fmt, cruises in TARGETS.items():
        for cruise in cruises:
            group = f[(f.cruise == cruise) & (f.mb_format == fmt)]
            group = group.sort_values("loo_n_overlap", ascending=False).head(36)
            rows, cells = choose(group, 12)
            selected.extend(rows)
            keys |= cells
    target_cruises = {r["cruise"] for r in selected}
    neighborhood = {cell + dy * 21601 + dx for cell in keys
                    for dy in (-1, 0, 1) for dx in (-1, 0, 1)}
    # Read frozen evidence only for file identities and overlap geography.
    # Its depth residuals are deliberately not used to select the sample.
    matched = []
    for batch in pq.ParquetFile(QC / "evidence/round_03.parquet").iter_batches(
            batch_size=500000, columns=["cruise_id", "unit_id", "cell_id"]):
        b = batch.to_pandas()
        parts = b.cell_id.str.split("_", expand=True)
        b["cell"] = parts[1].astype("int64") * 21601 + parts[2].astype("int64")
        b = b[b.cell.isin(neighborhood)]
        if len(b):
            matched.append(b[["cruise_id", "unit_id", "cell"]])
    e = pd.concat(matched, ignore_index=True).rename(
        columns={"cruise_id": "cruise", "unit_id": "filekey"})
    e = e.merge(f[["cruise", "filekey"]], on=["cruise", "filekey"])
    # HE/HLY cruise aliases are one acquisition and cannot supply independent votes.
    e = e[~e.cruise.str.match(r"HE\d")]
    covered = set()
    added = []
    candidates = {c: set(g.cell) for c, g in e.groupby("cruise")
                  if c not in target_cruises}
    while len(target_cruises | set(added)) < 46 and candidates:
        cruise = max(candidates, key=lambda c: len(candidates[c] - covered))
        covered |= candidates.pop(cruise)
        added.append(cruise)
    all_cruises = target_cruises | set(added)
    for cruise in sorted(all_cruises):
        overlap = e[e.cruise == cruise].groupby("filekey").size().rename("target_overlap")
        group = f[f.cruise == cruise].merge(overlap, on="filekey")
        group = group.sort_values("target_overlap", ascending=False).head(80)
        rows, _ = choose(group, 24, neighborhood)
        selected.extend(rows)
    result = pd.DataFrame(selected).drop_duplicates(["cruise", "filekey"])
    result["selection_role"] = np.where(result.cruise.isin(target_cruises),
                                        "target_and_reference", "reference")
    result.to_parquet(OUT / "selected_files.parquet", index=False)
    result.to_csv(OUT / "selected_files.tsv", sep="\t", index=False)
    np.save(OUT / "target_cells.npy", np.array(sorted(keys), dtype=np.int64))
    summary = {"cruises": result.cruise.nunique(), "files": len(result),
               "expected_selected_beams": int(result.n_selected.sum()),
               "source_bytes": int(result.raw_bytes.sum()),
               "target_cruises": sorted(target_cruises), "added_cruises": added,
               "formats": result.groupby("mb_format").size().to_dict()}
    (OUT / "selection.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
