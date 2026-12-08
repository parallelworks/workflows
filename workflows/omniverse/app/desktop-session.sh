#!/bin/bash
# A platform desktop session with Isaac Sim in it, for the desktop workflow
# (yamls/general-desktop.yaml), which sources inputs.sh first and runs this on the
# resource's login node, in the run's directory.
#
# pw sessions create starts the session on this node or, with cluster_scheduler, on a
# compute node the platform schedules through one of the cluster's environments: it
# submits the scheduler job (the session's worker), and the session starts when the job
# does. Isaac Sim is then started on the session's display, by app/desktop-node.sh, run
# here or on the worker's node through pw ssh worker/<id>, and the step ends when Kit
# reports "app ready". The run's directory and the install directory must be on a file
# system the compute node shares.
#
# The session's display is not in its record. On this node it is the one VNC server of
# this user that was not running before the session was created; on a compute node it
# is the one started inside the worker's scheduler job.
#
# Stopping the session (the Sessions page, or pw sessions stop <name>) is the whole
# teardown: Isaac Sim exits when its X server goes away, and a scheduled session's
# worker and scheduler job end with it. Before Isaac Sim is ready, cancel.sh does it:
# written here first, run by the step's cleanup and by every failure below.
#
# Reads session_name, session_resource, desktop_app, desktop_stage,
# service_parent_install_dir, ready_minutes and, for a scheduled session,
# cluster_scheduler, cluster_environment, cluster_time, cluster_cpus, cluster_gpus,
# cluster_directives_file, cluster_parameters_file and resource_scheduler_type. Writes
# isaac-sim.log and, once Kit is ready, isaac-sim.ready, which makes cancel.sh leave the
# session running.
set -eo pipefail
set -x

node_script="workflows/omniverse/app/desktop-node.sh"
log="${PWD}/isaac-sim.log"
rm -f isaac-sim.ready isaac-sim.exit worker.id

# Works from nothing: a cancel can come at any moment of this script
cat > cancel.sh <<EOF
#!/bin/bash
cd "${PWD}"
if [ -f isaac-sim.ready ]; then
    exit 0
fi
export PATH="\${HOME}/pw:\${PATH}"
if [ -s worker.id ]; then
    timeout 60 pw ssh "worker/\$(cat worker.id)" "cd '${PWD}' && bash ${node_script} stop ${session_name}" > /dev/null 2>&1 || true
else
    bash ${node_script} stop "${session_name}" > /dev/null 2>&1 || true
fi
pw sessions stop "${session_name}" > /dev/null 2>&1 || true
EOF
chmod +x cancel.sh

f_fail() {
    echo "::error title=Error::$1"
    bash cancel.sh
    exit 1
}

on_node() {
    if [ -s worker.id ]; then
        pw ssh "worker/$(cat worker.id)" "cd '${PWD}' && bash ${node_script} $(printf '%q ' "$@")"
    else
        bash "${node_script}" "$@"
    fi
}

# "<display> <X authority file>" lines only, whatever else the node's shell prints
displays() {
    on_node displays "$@" | grep -E '^[0-9]+( |$)' || true
}

# The environment named after the scheduler's default partition or queue, which the
# platform detects for every one of them
default_environment() {
    case "${resource_scheduler_type}" in
        slurm) sinfo -h -o '%P' 2> /dev/null | sed -n 's/\*$//p' | head -n 1 || true ;;
        pbs) qmgr -c 'list server default_queue' 2> /dev/null | sed -n 's/.*default_queue = //p' | head -n 1 || true ;;
    esac
}

# While the scheduler holds the session's job the step only waits, and nothing else in
# the run says on what: once a minute, the worker jobs this user has in the queue. A
# cloud node that cannot be created shows as CONFIGURING here for as long as the
# scheduler's resume timeout, and as failed in pw cluster view <cluster>
queue_watch() {
    set +x
    local jobs
    # ends with the step, however the step ends
    while sleep 60 && kill -0 $$ 2> /dev/null; do
        case "${resource_scheduler_type}" in
            slurm) jobs="$(squeue -h -u "$(id -un)" -o '%j job %i %T for %M on %R' 2> /dev/null | sed -n 's/^pw-worker-[^ ]* //p' | paste -sd ';' - || true)" ;;
            pbs) jobs="$(qstat -u "$(id -un)" 2> /dev/null | awk '/pw-worker/ {print "job", $1, "state", $10}' | paste -sd ';' - || true)" ;;
            *) jobs="" ;;
        esac
        echo "Waiting for the scheduler, $(( SECONDS / 60 )) min so far; this user's session jobs in the queue: ${jobs:-none listed}"
    done
}
watcher=""
stop_watch() {
    if [ -n "${watcher}" ]; then
        pkill -P "${watcher}" 2> /dev/null || true
        kill "${watcher}" 2> /dev/null || true
        watcher=""
    fi
}
trap stop_watch EXIT

if ! [ -f "${service_parent_install_dir}/omniverse/isaac-sim-gui.sh" ]; then
    echo "::error title=Error::No ${service_parent_install_dir}/omniverse/isaac-sim-gui.sh; the controller step installs it"
    exit 1
fi

create=(pw sessions create --type desktop --name "${session_name}" --wait)
where="$(hostname)"
if [ "${cluster_scheduler:-false}" = true ]; then
    environment="${cluster_environment:-$(default_environment)}"
    if [ -z "${environment}" ]; then
        pw environments ls --cluster "${session_resource}" || true
        f_fail "No environment was given and the scheduler names no default partition or queue; give one of the environments above"
    fi
    create+=(--environment "${environment}")
    if [ -n "${cluster_time:-}" ]; then
        create+=(--param "walltime=${cluster_time}")
    fi
    if [[ "${cluster_cpus:-0}" =~ ^[0-9]+$ ]] && [ "${cluster_cpus:-0}" -gt 0 ]; then
        create+=(--param "cpusPerTask=${cluster_cpus}")
    fi
    # The GPU request goes ahead of the form's directives, so one typed there wins
    directives=""
    if [[ "${cluster_gpus:-0}" =~ ^[0-9]+$ ]] && [ "${cluster_gpus:-0}" -gt 0 ]; then
        case "${resource_scheduler_type}" in
            pbs)
                cores="${cluster_cpus:-1}"
                [[ "${cores}" =~ ^[0-9]+$ ]] && [ "${cores}" -gt 0 ] || cores=1
                directives="#PBS -l select=1:ncpus=${cores}:ngpus=${cluster_gpus}"
                ;;
            *) directives="#SBATCH --gres=gpu:${cluster_gpus}" ;;
        esac
    fi
    typed="$(sed -e 's/[[:space:]]*$//' -e '/^$/d' "${cluster_directives_file}" 2> /dev/null || true)"
    newline=$'\n'
    if [ -n "${typed}" ]; then
        directives="${directives:+${directives}${newline}}${typed}"
    fi
    if [ -n "${directives}" ]; then
        create+=(--param "schedulerDirectives=${directives}")
    fi
    while IFS= read -r line; do
        line="$(echo "${line}" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
        case "${line}" in
            ""|"#"*) ;;
            *=*) create+=(--param "${line}") ;;
            *) f_fail "A scheduling parameter is key=value, one per line, got '${line}'" ;;
        esac
    done < <(cat "${cluster_parameters_file}" 2> /dev/null || true)
    where="a compute node of the environment ${environment}"
    echo "Scheduling the desktop session ${session_name} on ${session_resource} through the environment ${environment}; it starts when the scheduler job does"
else
    before="$(displays)"
    echo "Starting the desktop session ${session_name} on ${session_resource}"
fi

if [ "${cluster_scheduler:-false}" = true ]; then
    queue_watch &
    watcher=$!
fi
created=0
"${create[@]}" "${session_resource}" || created=$?
stop_watch
if [ "${created}" -ne 0 ]; then
    if [ "${cluster_scheduler:-false}" = true ]; then
        pw environments ls --cluster "${session_resource}" || true
        pw environments get --cluster "${session_resource}" "${environment}" || true
        f_fail "pw sessions create could not schedule the desktop session ${session_name} through the environment ${environment} of ${session_resource}; its environments and the parameters ${environment} accepts are above"
    fi
    f_fail "pw sessions create could not start the desktop session ${session_name} on ${session_resource}"
fi

job=""
if [ "${cluster_scheduler:-false}" = true ]; then
    # The session's record names its worker and the scheduler job behind it
    pw sessions ls -o json > sessions.json || true
    read -r worker job node < <(python3 - "${session_name}" <<'PYEOF'
import json, sys
text = open("sessions.json").read()
start = text.find("[")
sessions = json.loads(text[start:text.rfind("]") + 1]) if start >= 0 else []
for session in sessions:
    if isinstance(session, dict) and session.get("name") == sys.argv[1]:
        scheduling = session.get("scheduling") or {}
        print(scheduling.get("workerId") or "-", scheduling.get("schedulerJobId") or "-",
              scheduling.get("nodeHostname") or scheduling.get("hostname") or "its-node")
        break
PYEOF
    ) || true
    if [ -z "${worker:-}" ] || [ "${worker}" = - ]; then
        cat sessions.json
        f_fail "The session ${session_name} is running, but its record above names no worker, so its node cannot be reached"
    fi
    echo "${worker}" > worker.id
    [ "${job}" = - ] && job=""
    if ! node="$(on_node hostname | tail -n 1)"; then
        f_fail "pw ssh worker/${worker} could not run ${node_script} in ${PWD}; the run's directory must be on a file system the compute nodes share"
    fi
    where="${node} (scheduler job ${job:-unknown}, worker ${worker})"
    echo "The session runs on ${where}"
fi

# The session reports running once its VNC server is up; allow a minute regardless
new=""
for _ in $(seq 1 30); do
    # a pw ssh that fails once is tried again by the loop, not the end of the step
    if [ -s worker.id ]; then
        new="$(displays "${job}")"
        # A scheduler that does not pass its job id down still leaves one VNC server on a node of its own
        [ -n "${new}" ] || new="$(displays)"
    else
        new="$(comm -13 <(echo "${before}") <(displays) | sed '/^$/d')"
    fi
    [ -n "${new}" ] && break
    sleep 2
done
if [ -z "${new}" ]; then
    f_fail "The session ${session_name} started no VNC server on ${where}"
fi
if [ "$(echo "${new}" | wc -l)" -gt 1 ]; then
    f_fail "The session's display is unknown: ${where} has several new desktops of yours (displays $(echo "${new}" | cut -d' ' -f1 | tr '\n' ' ')); stop the others or run the workflow again"
fi
display="${new%% *}"
auth="${new#* }"
echo "The session's display is :${display}"

on_node start "${session_name}" "${display}" "${auth}"
echo "Isaac Sim's output goes to ${log}"

budget=$(( ${ready_minutes:-15} * 60 ))
start=${SECONDS}
# the wait is not traced: one line every five seconds for minutes
set +x
starved=""
until grep -q "app ready" "${log}" 2> /dev/null; do
    if [ -f isaac-sim.exit ]; then
        tail -n 20 "${log}"
        f_fail "Isaac Sim exited with status $(cat isaac-sim.exit) before its window opened; its output is in ${log}"
    fi
    # A renderer that cannot allocate keeps Kit alive and never ready. When it is still
    # failing frames a minute after its first such line, the run fails with what holds
    # the GPU, not at the full budget; a renderer that recovered fails no more frames
    if grep -q "Out of GPU memory" "${log}" 2> /dev/null; then
        failing=$(grep -c "Rendering failed" "${log}" 2> /dev/null || true)
        if [ -z "${starved}" ]; then
            starved="${SECONDS}"
            failed_then="${failing}"
        elif (( SECONDS - starved > 60 )); then
            if [ "${failing}" -gt "${failed_then}" ]; then
                on_node gpus || true
                f_fail "Isaac Sim ran out of GPU memory on ${where} and is not rendering; the GPUs and what they hold are above, and its output is in ${log}"
            fi
            starved="${SECONDS}"
            failed_then="${failing}"
        fi
    fi
    if (( SECONDS - start > budget )); then
        tail -n 20 "${log}"
        f_fail "Isaac Sim was not ready after ${ready_minutes:-15} minutes; its output is in ${log}"
    fi
    sleep 5
done
touch isaac-sim.ready

url="https://${PW_PLATFORM_HOST}/sessions/${PW_USER}/${session_name}/vnc"
echo "::notice title=Desktop session::Isaac Sim is open in the desktop session ${session_name} on ${where} after $(( SECONDS - start )) seconds: ${url} (also under Sessions). Stopping the session (pw sessions stop ${session_name}) ends Isaac Sim$([ -s worker.id ] && echo ' and releases the node')."
echo "SESSION_NAME=${session_name}" >> "${OUTPUTS:-/dev/null}"
echo "SESSION_URL=${url}" >> "${OUTPUTS:-/dev/null}"
