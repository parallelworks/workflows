# One case of the study: the scenario run once by MATSim with this case's random seed, then its
# table of volumes and travel times per road. The lines above this one, written by preprocessing,
# set the paths, the form's values and the case's number. The scenario folder is only read: the
# case works in a folder of its own.
set -o pipefail -x
exit_file="${study_dir}/jobs/case_${case}.exit"
child=""
finish() { echo "ended $(date -u +%FT%TZ)"; echo "$1" > "${exit_file}"; exit "$1"; }
# a cancel or the walltime reaches this shell alone: pass it on to MATSim, and do not wait for
# the output it would still write while shutting down
stop() {
  trap - TERM INT HUP
  if [ -n "${child}" ]; then
    kill -TERM -- "-${child}" 2>/dev/null
    for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 "${child}" 2>/dev/null || break; sleep 1; done
    kill -KILL -- "-${child}" 2>/dev/null
  fi
  finish "$1"
}
trap 'stop 143' TERM
trap 'stop 130' INT
trap 'stop 129' HUP
echo "started $(date -u +%FT%TZ) on $(hostname)"
. "${study_env}"
dir="${study_dir}/cases/case_${case}"
cores="${SLURM_CPUS_PER_TASK:-${NCPUS:-${study_cores:-1}}}"
seed=$(( study_seed + case - 1 ))
mkdir -p "${dir}"
rm -f "${dir}/roads.csv" "${dir}/case.json"
config="$(python3 "${app_dir}/case_config.py" --scenario "${scenario_dir}" --config "${scenario_config}" --case-dir "${dir}" \
  --seed "${seed}" --threads "${cores}" ${study_iterations:+--iterations "${study_iterations}"})" || finish 1
echo "case ${case}: seed ${seed}, ${cores} threads, ${study_memory_gb} GB of Java heap"
# the runtime was installed on the login node, for its kind of processor
if ! java -version > /dev/null 2>&1; then
  echo "::error::case ${case}: the Java runtime in ${JAVA_HOME} does not start on $(hostname) ($(uname -m)): it was installed on the login node, and this node needs the same kind of processor and system libraries"
  finish 1
fi
began=$(date +%s)
set -m
java "-Xmx${study_memory_gb}g" -cp "${MATSIM_JAR}" org.matsim.run.RunMatsim "${config}" > "${dir}/matsim.log" 2>&1 &
child=$!
set +m
wait "${child}"
status=$?
child=""
matsim_seconds=$(( $(date +%s) - began ))
if [ "${status}" != 0 ]; then
  tail -n 40 "${dir}/matsim.log"
  echo "::error::case ${case}: MATSim ended with status ${status}; its log is ${dir}/matsim.log"
  finish "${status}"
fi
roads="$(python3 "${app_dir}/roads.py" "${dir}/output" "${dir}/roads.csv")" || finish 1
cat > "${dir}/case.json.tmp" <<CASE_EOF
{"case": ${case}, "seed": ${seed}, "threads": ${cores}, "host": "$(hostname)", "matsim_seconds": ${matsim_seconds}, "roads": ${roads}}
CASE_EOF
mv "${dir}/case.json.tmp" "${dir}/case.json"
echo "case ${case} done: ${roads}"
finish 0
