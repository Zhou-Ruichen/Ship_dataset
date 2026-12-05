#!/usr/bin/env bash
set -euo pipefail
cd /mnt/data2/00-Data/ship_r4_config_qc_dev
work=/mnt/data3/ship_work/r4_config_qc_verify
task=.trellis/tasks/12-06-r4-config-and-general-qc
data=/mnt/data2/00-Data/ship
d4=/mnt/data5/00-Data/ship/ncei/_work/r3_ncei_6tb_processing
t2=/mnt/data3/ship_work/mb183_cross_track_r4
environment="$data/ncei/derived/mbsystem_environments/5.8.3beta16-1d9a52ce+48093946+readfix"
export TMPDIR="$work/_scratch" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
mkdir -p "$TMPDIR"
run_task() {
    local script=$1
    shift
    taskset -c 0-15 /opt/miniforge3/bin/python -c \
      'import runpy,sys; script=sys.argv.pop(1); runpy.run_path(script,run_name="__main__")' \
      "$task/$script" "$@"
}
run_task verify_inputs.py --config-root ncei/swath/config --d4-root "$d4" --t2-root "$t2" \
  --data-root "$data" --frozen-root "$data/ncei/derived/swath_rebuild_20261120" \
  --output "$work/input_audit.json" --scratch "$TMPDIR"
run_task verify_navigation.py --cases "$task/navigation_cases.tsv" \
  --output "$work/navigation" --scratch "$TMPDIR" --environment "$environment" \
  > "$work/navigation_cache.log" 2>&1
run_task verify_navigation.py --cases "$task/navigation_cases.tsv" \
  --output "$work/rebuild" --scratch "$TMPDIR" --environment "$environment" \
  --rebuild-reference /mnt/data5/00-Data/ship/ncei/derived/swath_r3_6tb_20261204_joint_input \
  --qc-reference /mnt/data5/00-Data/ship/ncei/derived/swath_qc_r3_6tb_20261204 \
  --exclusions ncei/swath/config/r4_excluded_pings.tsv > "$work/rebuild.log" 2>&1
run_task verify_navigation.py --cases "$task/frozen_sample_cases.tsv" \
  --output "$work/frozen_navigation" --scratch "$TMPDIR" --environment "$environment" \
  > "$work/frozen_navigation.log" 2>&1
run_task verify_cli_profile.py --config-root ncei/swath/config --t2-root "$t2" \
  --data-root "$data" --output "$work/profile_committed_run" --scratch "$TMPDIR" \
  > "$work/profile_committed_run.log" 2>&1
taskset -c 0-15 /opt/miniforge3/bin/python -m pytest _common/tests/ -q -rs \
  > "$work/pytest_miniforge.log" 2>&1
taskset -c 0-15 /opt/miniforge3/envs/torch29/bin/python -m pytest _common/tests/ -q -rs \
  > "$work/pytest_torch29.log" 2>&1
