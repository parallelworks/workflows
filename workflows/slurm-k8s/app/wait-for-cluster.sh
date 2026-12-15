#!/bin/bash
# The run's evidence that the cluster works: it completes once the API server
# answers, the controller node is Ready and the autoscaler has reported every worker
# pool, which it only does after a full loop against the SLURM provider. Only then
# is a new cluster marked ready, which is what lets it outlive this run: without
# the mark, the job's cleanup removes the installation.
set -o pipefail
cd "${PW_PARENT_JOB_DIR:-${PWD}}"
source inputs.sh
source workflows/slurm-k8s/app/lib.sh

fail() {
    echo "::error title=Error::$1"
    kubectl -n kube-system logs deployment/cluster-autoscaler --tail=30 2> /dev/null
    exit 1
}

mode=$(cat mode 2> /dev/null)
source "${state_dir}/cluster.env" || fail "The cluster on $(hostname -s) has no ${state_dir}/cluster.env"

pools=$(python3 -c 'import json, sys; print(" ".join(p["id"] for p in json.load(open(sys.argv[1]))["pools"]))' "${state_dir}/autoscaler/config.json")
[ -n "${pools}" ] || fail "Could not read the worker pools of the cluster on $(hostname -s) from ${state_dir}/autoscaler/config.json"
waited=0
while true; do
    ready=$(kubectl get --raw /readyz 2> /dev/null)
    node=$(kubectl get node control-plane -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}' 2> /dev/null)
    status=$(kubectl -n kube-system get configmap cluster-autoscaler-status -o jsonpath='{.data.status}' 2> /dev/null)
    reported=""
    for pool in ${pools}; do
        grep -q "name: ${pool}\$" <<< "${status}" && reported="${reported} ${pool}"
    done
    echo "$(date) API server: ${ready:-no answer}; controller node Ready: ${node:-?}; pools the autoscaler reports:${reported:- none} (of: ${pools})"
    if [ "${ready}" == "ok" ] && [ "${node}" == "True" ] && [ "$(wc -w <<< "${reported}")" -eq "$(wc -w <<< "${pools}")" ]; then
        break
    fi
    [ ${waited} -lt 600 ] || fail "The cluster on $(hostname -s) was not ready within ${waited} s"
    sleep 10
    waited=$((waited + 10))
done

what="Kubernetes was already running on ${resource_name} and is in order. It keeps the worker pools, the autoscaling and the Kubernetes settings it was created with, whatever this run's form held: to change them, remove the cluster and start it again. It runs"
if [ "${mode}" == "install" ]; then
    sudo touch "${ready_file}" || fail "Could not mark the cluster on $(hostname -s) as ready"
    what="Kubernetes ${kubernetes_version} is now running on ${resource_name}"
fi
echo "::notice::${what} with worker pools: ${pools}. Its API server is ${api_url} (TCP port 6443 of the controller must be open to the platform and to kubectl clients). It stays after this run: run this workflow again to check it, and with the action 'Remove the cluster' to remove it."
