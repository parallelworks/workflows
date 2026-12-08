
# The export itself, after the variables prepare.sh writes above (export_app, env_file,
# exit_file, summary_file and the exporter's arguments). Records its own exit status,
# since the submitter does not forward it. The exporter runs in the background so a
# scancel, a walltime or a cancel of the run is recorded too, and the signal is passed
# on to it: SLURM signals this script alone, not its children. The traps come before
# anything else, so a signal while the environment loads is recorded as one.
set -o pipefail
set -x
exporter=""
trap 'echo $? > "${exit_file}"' EXIT
trap '[ -n "${exporter}" ] && kill -TERM ${exporter} 2> /dev/null && wait ${exporter}; exit 143' TERM HUP
trap '[ -n "${exporter}" ] && kill -TERM ${exporter} 2> /dev/null && wait ${exporter}; exit 130' INT

source "${env_file}"
python "${export_app}/export_usd.py" "${arguments[@]}" --summary "${summary_file}" &
exporter=$!
wait ${exporter}
