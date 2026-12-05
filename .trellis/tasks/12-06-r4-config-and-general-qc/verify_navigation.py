"""Cache source fixes, then compare navigation selection on declared file cases.

Run from the repository root through ``runpy.run_path``; see ``commands.sh``.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json

import numpy as np
import pandas as pd

from ncei.swath import aggregation, decode, exclusions, pipeline, quality, selection, sources


def cache(row, output, scratch, environment):
    path = output / f'{row.filekey}.parquet'
    if not path.exists():
        source = sources.Source(row.cruise, Path(row.source_path), Path(row.source_path).parent,
                                Path(row.source_path).name, 0, row.filekey, int(row.mb_format), 'raw', 0)
        with TemporaryDirectory(dir=scratch) as name:
            work = Path(name)
            raw = decode.prepare_input(source, work, environment)
            navigation = decode.navigation_listing(decode.listing_args(raw, source.mb_format, environment), work)
            navigation.to_parquet(path, index=False)
    nav = pd.read_parquet(path)
    rejected, _ = quality.navigation_speed(nav, 100.)
    print(json.dumps(dict(filekey=row.filekey, pings=len(nav), old_rejected=int(rejected.sum()),
                         lat_min=nav.ping_lat.min(), lat_max=nav.ping_lat.max())), flush=True)


def compare_navigation(rows, output):
    results = []
    for row in rows.itertuples(index=False):
        nav = pd.read_parquet(output / f'{row.filekey}.parquet')
        old, _ = quality.navigation_speed(nav, 100.)
        continuity = quality.navigation_continuity(nav, 100., 120., 100.)
        retained = nav.loc[nav.valid_ping_navigation & ~(old | continuity)]
        results.append(dict(cruise=row.cruise, filekey=row.filekey, pings=len(nav),
                            additional_rejected_pings=int((continuity & ~old).sum()),
                            continuity_rejected_pings=int(continuity.sum()),
                            retained_latitude_span_deg=retained.ping_lat.max() - retained.ping_lat.min()))
    pd.DataFrame(results).to_csv(output / 'comparison.tsv', sep='\t', index=False, na_rep='NA')


def rebuild(row, output, scratch, environment, invalid, reference_root):
    """Execute the production file selection and compare it with frozen file cells."""
    directory = output / row.filekey
    directory.mkdir(parents=True, exist_ok=True)
    record = directory / 'file.json'
    if not record.exists():
        path = Path(row.source_path)
        source = sources.Source(row.cruise, path, path.parent, Path(path.name),
                                int(row.file_ordinal), row.filekey, int(row.mb_format), 'raw', path.stat().st_size)
        result = pipeline.process_file((source, 'raw', np.array([], dtype='int64'), None),
                                       temp=directory, scratch=scratch, invalid_pings=invalid,
                                       environment=environment,
                                       options=quality.QualityOptions(select_versions=False,
                                                                      navigation_window_seconds=120))
        if result['status'] != 'ok':
            raise RuntimeError(result['error_detail'])
        sign = selection.depth_sign(result['sign_depth_counts'])[1]
        aggregation.aggregate_file(directory / f'{row.filekey}.parquet', directory / 'cells',
                                   row.cruise, row.filekey, int(row.mb_format), sign)
        record.write_text(json.dumps(result, indent=2, default=str) + '\n')
        (directory / f'{row.filekey}.parquet').unlink()
    before = pd.read_parquet(reference_root / row.file_cells_path).set_index('cell_id')
    after = pd.read_parquet(directory / 'cells' / f'{row.filekey}.parquet').set_index('cell_id')
    lost = before.loc[~before.index.isin(after.index)].reset_index()
    lost.assign(cruise=row.cruise, filekey=row.filekey).to_csv(directory / 'lost_cells.tsv', sep='\t', index=False)
    common = before.index.intersection(after.index)
    summary = dict(cruise=row.cruise, filekey=row.filekey,
                   before_cells=len(before), after_cells=len(after), lost_cells=len(lost),
                   added_cells=int((~after.index.isin(before.index)).sum()),
                   removed_soundings=int(before.n_points_pass.sum() - after.n_points_pass.sum()),
                   changed_common_cells=int((before.loc[common, 'n_points_pass'] != after.loc[common, 'n_points_pass']).sum()),
                   changed_common_depths=int((before.loc[common, 'median_depth_m'] != after.loc[common, 'median_depth_m']).sum()),
                   before_latitude_span_deg=(before.lat_bin.max()-before.lat_bin.min())/60,
                   after_latitude_span_deg=(after.lat_bin.max()-after.lat_bin.min())/60)
    print(json.dumps(summary), flush=True)
    return summary


def tvu_impact(rows, output, reference):
    removed = pd.concat([
        pd.read_parquet(path, columns=['unit_id', 'cell_id'])
        for path in (reference / 'navigation_removed_cells.parquet',
                     reference / 'cruise_removed_cells.parquet', reference / 'removed_cells.parquet')
        if path.is_file()
    ], ignore_index=True)
    evidence, summaries = [], []
    for row in rows.itertuples(index=False):
        lost = pd.read_csv(output / row.filekey / 'lost_cells.tsv', sep='\t')
        previous = removed.loc[removed.unit_id.eq(row.filekey), 'cell_id']
        lost['was_tvu_retained'] = ~lost.cell_id.isin(previous)
        evidence.append(lost[['cruise', 'filekey', 'cell_id', 'lon_bin', 'lat_bin',
                              'n_points_pass', 'was_tvu_retained']])
        retained = lost.loc[lost.was_tvu_retained]
        summaries.append(dict(cruise=row.cruise, filekey=row.filekey,
                              lost_tvu_retained_cells=len(retained),
                              removed_tvu_retained_soundings=int(retained.n_points_pass.sum())))
    pd.concat(evidence, ignore_index=True).to_csv(output / 'lost_cell_evidence.tsv', sep='\t', index=False)
    pd.DataFrame(summaries).to_csv(output / 'tvu_impact.tsv', sep='\t', index=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cases', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--scratch', type=Path, required=True)
    ap.add_argument('--environment', type=Path, required=True)
    ap.add_argument('--rebuild-reference', type=Path)
    ap.add_argument('--exclusions', type=Path)
    ap.add_argument('--qc-reference', type=Path)
    args = ap.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    rows = pd.read_csv(args.cases, sep='\t')
    if args.rebuild_reference:
        invalid = exclusions.load(args.exclusions)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda row: rebuild(row, args.output, args.scratch, args.environment,
                                                       invalid, args.rebuild_reference), rows.itertuples(index=False)))
        pd.DataFrame(results).to_csv(args.output / 'file_cell_comparison.tsv', sep='\t', index=False)
        if args.qc_reference:
            tvu_impact(rows, args.output, args.qc_reference)
    else:
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda row: cache(row, args.output, args.scratch, args.environment), rows.itertuples(index=False)))
        compare_navigation(rows, args.output)


if __name__ == '__main__':
    main()
