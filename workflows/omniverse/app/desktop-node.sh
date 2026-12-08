#!/bin/bash
# The part of the desktop workflow that runs on the node the session is on: the login
# node, or the compute node of a session the scheduler placed, which the workflow's step
# reaches with pw ssh worker/<id>. Run from the run's directory, which both nodes see.
#
#   desktop-node.sh hostname
#       This node's name, which also proves the run's directory is visible here.
#   desktop-node.sh gpus
#       This node's GPUs with their memory in use, and the processes that hold it.
#   desktop-node.sh displays [scheduler job id]
#       This user's VNC servers on this node, one "<display> <X authority file>" per
#       line; with a job id, only those started inside that scheduler job.
#   desktop-node.sh start <session name> <display> <X authority file>
#       Starts Isaac Sim on that display, detached in a session of its own so it
#       outlives the step and the run. Its output goes to isaac-sim.log and, when it
#       ends, its exit status to isaac-sim.exit, both in the run's directory.
#   desktop-node.sh stop <session name>
#       Ends what start started for that session: TERM to its whole process session,
#       KILL after ten seconds. Finds it by command line, so it works without any file
#       the step may not have got to write.
#
# start reads desktop_app, desktop_stage, service_parent_install_dir, software_sif and
# software_sif_registry from inputs.sh.
set -o pipefail
set -x

command="$1"
shift

case "${command}" in
    hostname)
        hostname
        ;;
    gpus)
        nvidia-smi --query-gpu=index,name,memory.used,memory.total --format=csv,noheader || true
        nvidia-smi --query-compute-apps=pid,used_memory,process_name --format=csv,noheader || true
        ;;
    displays)
        job="${1:-}"
        for pid in $(pgrep -u "$(id -u)" -x Xvnc || true); do
            if [ -n "${job}" ] && ! tr '\0' '\n' < "/proc/${pid}/environ" 2> /dev/null |
                    grep -qE "^(SLURM_JOB_ID|SLURM_JOBID|PBS_JOBID)=${job}([.].*)?$"; then
                continue
            fi
            display=""
            auth=""
            previous=""
            while IFS= read -r -d '' arg; do
                case "${arg}" in
                    :[0-9]*) [ -z "${display}" ] && display="${arg#:}" ;;
                esac
                [ "${previous}" = -auth ] && auth="${arg}"
                previous="${arg}"
            done < "/proc/${pid}/cmdline" 2> /dev/null
            if [ -n "${display}" ]; then
                echo "${display} ${auth}"
            fi
        done | sort
        ;;
    start)
        session="$1"
        display="$2"
        auth="$3"
        rm -f isaac-sim.exit
        setsid bash "$0" run "${session}" "${display}" "${auth}" > isaac-sim.log 2>&1 < /dev/null &
        echo "Isaac Sim started on $(hostname), display :${display} (pid $!)"
        ;;
    run)
        # The detached session leader: its command line names the session, which is how
        # stop finds it, and everything Isaac Sim starts stays in its process session
        display="$2"
        auth="$3"
        source inputs.sh
        launcher="${service_parent_install_dir}/omniverse/isaac-sim-gui.sh"
        status=0
        DISPLAY=":${display}" XAUTHORITY="${auth}" \
            OMNIVERSE_SIF="${software_sif:-${service_parent_install_dir}/omniverse/containers/isaac-sim-${software_sif_registry##*:}.sif}" \
            bash "${launcher}" "${desktop_app}" "${desktop_stage:-}" || status=$?
        echo "${status}" > isaac-sim.exit
        exit "${status}"
        ;;
    stop)
        session="$1"
        leaders=$(pgrep -u "$(id -u)" -f "desktop-node[.]sh run ${session} " || true)
        for leader in ${leaders}; do
            pkill -TERM -s "${leader}" || true
        done
        for leader in ${leaders}; do
            for _ in $(seq 1 10); do
                pgrep -s "${leader}" > /dev/null || break
                sleep 1
            done
            pkill -KILL -s "${leader}" || true
        done
        ;;
    *)
        echo "usage: $0 hostname | gpus | displays [job id] | start <session> <display> <xauth> | stop <session>" >&2
        exit 1
        ;;
esac
