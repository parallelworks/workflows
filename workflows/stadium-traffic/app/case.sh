# One case of the study: its simulations side by side on this job's cores. The lines above this
# one, written by preprocessing, set the paths, the form's values and the case number.
set -o pipefail -x
exit_file="${study_dir}/jobs/case_${case}.exit"
export TRAFFIC_SCRATCH="$(mktemp -d "${TMPDIR:-/tmp}/stadium-traffic.XXXXXX")"
child=""
finish() { rm -rf "${TRAFFIC_SCRATCH}"; echo "$1" > "${exit_file}"; exit "$1"; }
# a cancel or the walltime reaches this shell alone: pass it on to the simulations
stop() { trap - TERM INT HUP; [ -n "${child}" ] && kill -TERM -- "-${child}" 2>/dev/null; finish "$1"; }
trap 'stop 143' TERM
trap 'stop 130' INT
trap 'stop 129' HUP
. "${study_env}"
set -m
python "${app_dir}/run_batch.py" --study "${study_dir}" --net "${model_dir}" \
  --scenarios "${study_scenarios}" --roads "${study_roads}" --seed "${study_seed}" --case "${case}" &
child=$!
set +m
wait "${child}"
finish $?
