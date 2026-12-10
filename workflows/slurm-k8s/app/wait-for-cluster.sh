#!/bin/bash
# The run's evidence that the cluster works: it completes once the API server
# answers, the controller node is Ready and the autoscaler has reported every worker
# pool, which it only does after a full loop against the SLURM provider. It fails
# the run when that never happens.
set -o pipefail
cd "${PW_PARENT_JOB_DIR:-${PWD}}"
source inputs.sh
source workflows/slurm-k8s/app/lib.sh

fail() {
    echo "::error title=Error::$1"
    kubectl -n kube-system logs deployment/cluster-autoscaler --tail=30 2> /dev/null
    exit 1
}

# The kubernetes job fails the run when it cannot install the cluster, which cancels
# this step: the limit here only keeps the wait from being open-ended
waited=0
until [ -f control-plane.started ]; do
    [ ${waited} -lt 1800 ] || fail "The control plane was not installed within ${waited} s"
    sleep 5
    waited=$((waited + 5))
done
source cluster.env

pools=$(python3 -c 'import json, sys; print(" ".join(p["id"] for p in json.load(open(sys.argv[1]))["pools"]))' "${state_dir}/autoscaler/config.json")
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

echo "::notice::Kubernetes ${kubernetes_version} is running on ${resource_name}, with worker pools: ${pools}. Its API server is ${api_url} (TCP port 6443 of the controller must be open to the platform and to kubectl clients) and its CA certificate is ${state_dir}/ca.crt on the controller. Cancel this run to remove the cluster."
