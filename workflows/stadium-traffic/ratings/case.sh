# One case of the study: one scenario with one demand case, its hours and its 15-minute intervals on
# this job's cores. The lines above this one, written by preprocessing, set the paths, the cores and
# the case's number. A case started again (a requeue after a lost node) goes on from the hours it
# has already solved.
set -o pipefail -x
umask 077
exit_file="${study_dir}/jobs/case_${case}.exit"
child=""
finish() {
  echo "ended $(date -u +%FT%TZ)"
  if [ "$1" != 0 ] && [ -d "${study_dir}/explorer/case_${case}" ] && [ ! -f "${study_dir}/explorer/case_${case}/results.out" ]; then
    echo "$1" > "${study_dir}/explorer/case_${case}/exit_code"
  fi
  echo "$1" > "${exit_file}"
  exit "$1"
}
# a cancel or the walltime reaches this shell alone: pass it on to the solvers
stop() { trap - TERM INT HUP; [ -n "${child}" ] && kill -TERM -- "-${child}" 2>/dev/null; finish "$1"; }
trap 'stop 143' TERM
trap 'stop 130' INT
trap 'stop 129' HUP
echo "started $(date -u +%FT%TZ) on $(hostname)"
. "${study_env}"
set -m
python "${app_dir}/ratings.py" case --work "${study_dir}" --id "${case}" \
  --procs "${SLURM_CPUS_PER_TASK:-${NCPUS:-${study_cores:-1}}}" &
child=$!
set +m
wait "${child}"
finish $?
