#!/bin/bash
# The action "release": ends every worker job and keeps the autoscaler from
# starting new ones, so that the SLURM cluster, which the platform does not stop
# while compute nodes are up, can be stopped. Kubernetes and everything in it
# stay. The provider starts again with the node, or with the next run of the
# action "start".
set -o pipefail
cd "${PW_PARENT_JOB_DIR:-${PWD}}"
source inputs.sh
source workflows/slurm-k8s/app/lib.sh

fail() {
    echo "::error title=Error::$1"
    exit 1
}

[ "$(cat mode 2> /dev/null)" == "release" ] || exit 0
sudo test -e "${ready_file}" || fail "The Kubernetes cluster on $(hostname -s) was never ready: run this workflow with the action 'Remove the cluster'"

set -x
# The provider first: a worker it was submitting would land behind the scancel.
# Stopped, not disabled: it starts with the node
sudo systemctl stop ${provider_unit}.service || fail "Could not stop the autoscaler's provider"
released=""
workers_left=true
for attempt in $(seq 1 30); do
    if jobs=$(worker_jobs "${cluster_tag}"); then
        if [ -z "${jobs}" ]; then
            workers_left=false
            break
        fi
        # A job stays listed for a while after its scancel
        released=$(printf '%s\n' ${released} ${jobs} | sort -u)
        scancel ${jobs}
    fi
    sleep 5
done
released=$(wc -w <<< "${released}")
{ set +x; } 2> /dev/null
[ "${workers_left}" == "false" ] || fail "Worker jobs are still listed after 150 s: $(worker_jobs "${cluster_tag}" | tr '\n' ' ')"

echo "::notice::The workers of the Kubernetes cluster on ${resource_name} are released (${released} job(s) cancelled) and no new one starts. Kubernetes and its workloads are kept; pods that ran on a worker wait. Stop the SLURM cluster once its compute nodes are down, which SLURM does after its suspend time. After starting it again, run this workflow with the action 'Start': the pods get new workers."
