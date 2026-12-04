"""Summarize the release census by format and support status."""

import json
from pathlib import Path

import pandas as pd

OUTPUT = Path('/mnt/data2/00-Data/ship/ncei/derived/swath_rebuild_20261112')


def main():
    frame = pd.read_parquet(OUTPUT / 'census.parquet')
    summary = frame[frame.n_files.gt(0)].groupby(['mb_format', 'supported'], dropna=False).agg(
        n_files=('n_files', 'sum'), raw_bytes=('raw_bytes', 'sum'), n_cruises=('cruise', 'nunique'),
    ).reset_index().sort_values('raw_bytes', ascending=False)
    summary['raw_GB'] = summary.raw_bytes / 1e9
    print(summary[['mb_format', 'supported', 'n_files', 'raw_GB', 'n_cruises']].to_string(index=False))
    print('\nUnsupported formats by input size:')
    print(summary[~summary.supported & summary.mb_format.notna()].head(10)[['mb_format', 'n_files', 'raw_GB', 'n_cruises']].to_string(index=False))
    report = {
        'n_cruises': frame.cruise.nunique(), 'n_files': int(frame.n_files.sum()),
        'raw_bytes': int(frame.raw_bytes.sum()),
        'supported_files': int(frame.loc[frame.supported, 'n_files'].sum()),
        'supported_bytes': int(frame.loc[frame.supported, 'raw_bytes'].sum()),
        'supported_cruises': frame.loc[frame.supported, 'cruise'].nunique(),
        'unsupported_files': int(frame.loc[~frame.supported, 'n_files'].sum()),
        'unsupported_bytes': int(frame.loc[~frame.supported, 'raw_bytes'].sum()),
        'unsupported_cruises': frame.loc[(~frame.supported) & frame.n_files.gt(0), 'cruise'].nunique(),
        'no_source_cruises': frame.loc[frame.status.eq('no_source_files'), 'cruise'].tolist(),
        'formats': json.loads(summary.to_json(orient='records')),
    }
    (OUTPUT / 'census_summary.json').write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    main()
