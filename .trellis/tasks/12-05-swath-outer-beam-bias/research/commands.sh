#!/usr/bin/env bash
# Reproduce the retained measurements from the frozen r3 inputs.
set -euo pipefail
cd /mnt/data2/00-Data/ship
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
outer_beam_scripts=.trellis/tasks/12-05-swath-outer-beam-bias/research
outer_beam_output=/mnt/data3/ship_work/swath_outer_beam_20261205

python "$outer_beam_scripts/select_files.py"
python "$outer_beam_scripts/sonar_models.py"
python -c 'import runpy; runpy.run_path(".trellis/tasks/12-05-swath-outer-beam-bias/research/decode_selected.py", run_name="__main__")' --workers 8
for stage in aggregate compare global; do
  python -c 'import runpy; runpy.run_path(".trellis/tasks/12-05-swath-outer-beam-bias/research/analyze.py", run_name="__main__")' "$stage"
done
python "$outer_beam_scripts/summarize.py"
python "$outer_beam_scripts/hydrosweep_followup.py" select-completion
python -c 'import runpy; runpy.run_path(".trellis/tasks/12-05-swath-outer-beam-bias/research/decode_selected.py", run_name="__main__")' --workers 8 --files-table "$outer_beam_output/hydrosweep_additional_files.parquet"
python "$outer_beam_scripts/hydrosweep_followup.py" complete
python "$outer_beam_scripts/hydrosweep_followup.py" select-other
python -c 'import runpy; runpy.run_path(".trellis/tasks/12-05-swath-outer-beam-bias/research/decode_selected.py", run_name="__main__")' --workers 8 --files-table "$outer_beam_output/mb183_other_cruise_files.parquet"
python "$outer_beam_scripts/hydrosweep_followup.py" compare-other
python "$outer_beam_scripts/mb183_profiles.py"
python "$outer_beam_scripts/final_numbers.py"

python - <<'PY'
import os
from pathlib import Path
import pandas as pd
os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:8])
out = Path("/mnt/data3/ship_work/swath_outer_beam_20261205")
f = pd.read_parquet("ncei/derived/swath_rebuild_20261120/files.parquet",
                    columns=["cruise", "mb_format", "n_selected"])
ids = f.loc[(f.mb_format == 183) & (f.n_selected > 0), "cruise"].unique().tolist()
d = pd.read_parquet("ncei/manifests/round2_download_log.parquet",
                    filters=[("survey_id", "in", ids), ("channel", "==", "platforms_tree")],
                    columns=["survey_id", "source_url"])
d = d[d.source_url.str.contains("/ships/", regex=False)].copy()
d["ship"] = d.source_url.str.extract(r"/ships/([^/]+)/")[0]
d = d.groupby("survey_id").agg(ship=("ship", lambda x: ",".join(sorted(set(x)))),
                               source_url=("source_url", "first")).reset_index()
d.to_csv(out / "mb183_ship_metadata.tsv", sep="\t", index=False)
PY
