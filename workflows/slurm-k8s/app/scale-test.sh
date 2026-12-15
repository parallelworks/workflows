#!/bin/bash
# Proves the elasticity end to end: a pod for the first worker pool makes the
# autoscaler submit a SLURM job and runs on the node that job provides, where it
# sees a GPU when the pool has them; once it is gone the node is released and its
# job leaves the queue.
set -o pipefail
cd "${PW_PARENT_JOB_DIR:-${PWD}}"
source inputs.sh
source workflows/slurm-k8s/app/lib.sh
# The cluster keeps the autoscaler's settings of the run that installed it
source "${state_dir}/cluster.env" 2> /dev/null
autoscaling_idle_minutes=${cluster_idle_minutes:-${autoscaling_idle_minutes}}
autoscaling_node_start_timeout_minutes=${cluster_node_start_timeout_minutes:-${autoscaling_node_start_timeout_minutes}}
pod="scale-test-${PW_RUN_SLUG}"
image=rancher/mirrored-library-busybox:1.38.0
# nvidia-smi needs libraries the image above does not have
gpu_image=nvcr.io/nvidia/cuda:13.4.3-base-ubi9

fail() {
    echo "::error title=Error::$1"
    kubectl describe pod "${pod}" 2> /dev/null | tail -n 15
    kubectl -n kube-system logs deployment/cluster-autoscaler --tail=20 2> /dev/null
    squeue --user "${USER}"
    kubectl delete pod "${pod}" --ignore-not-found --wait=false > /dev/null 2>&1
    exit 1
}

# The pool that grows first; where its nodes have GPUs the pod has to see one
read -r pool gpus < <(python3 -c 'import json, sys; pool = json.load(open(sys.argv[1]))["pools"][0]; print(pool["id"], pool["shape"].get("nvidia.com/gpu", 0))' "${state_dir}/autoscaler/config.json")
[ -n "${pool}" ] || fail "Could not read the worker pools from ${state_dir}/autoscaler/config.json"
runtime_class=""
gpu_limit=""
command='echo running on $HOSTNAME with $(nproc) CPUs && sleep 20'
if [ "${gpus:-0}" != "0" ]; then
    runtime_class="runtimeClassName: nvidia"
    gpu_limit="limits: {nvidia.com/gpu: 1}"
    image=${gpu_image}
    command='echo running on $HOSTNAME with $(nproc) CPUs && nvidia-smi -L && sleep 20'
fi

kubectl apply -f - <<HERE || fail "Could not create the test pod"
apiVersion: v1
kind: Pod
metadata:
  name: ${pod}
  namespace: default
spec:
  restartPolicy: Never
  ${runtime_class}
  nodeSelector:
    slurm.parallel.works/pool: ${pool}
  containers:
    - name: test
      image: ${image}
      command: ["sh", "-c", "${command}"]
      resources:
        requests:
          cpu: 500m
          memory: 256Mi
        ${gpu_limit}
HERE

budget=$(((autoscaling_node_start_timeout_minutes + 5) * 60))
waited=0
while true; do
    phase=$(kubectl get pod "${pod}" -o jsonpath='{.status.phase}' 2> /dev/null)
    node=$(kubectl get pod "${pod}" -o jsonpath='{.spec.nodeName}' 2> /dev/null)
    echo "$(date) pod ${phase:-?} on ${node:-no node yet}; worker jobs: $(squeue --noheader --user "${USER}" --format '%i:%j:%T:%N' | grep ":${job_prefix}-" | tr '\n' ' ')"
    [ "${phase}" == "Succeeded" ] && break
    [ "${phase}" != "Failed" ] || fail "The test pod failed on ${node}"
    [ ${waited} -lt ${budget} ] || fail "The test pod did not run within ${waited} s"
    sleep 15
    waited=$((waited + 15))
done
job=$(kubectl get node "${node}" -o jsonpath='{.metadata.labels.slurm\.parallel\.works/job-id}' 2> /dev/null)
host=$(kubectl get node "${node}" -o jsonpath='{.metadata.labels.slurm\.parallel\.works/hostname}' 2> /dev/null)
[ -n "${job}" ] || fail "The test pod ran on ${node}, which is not a worker of a SLURM job"
kubectl logs "${pod}"
echo "$(date) The test pod ran on ${node}: SLURM job ${job} on ${host}"
kubectl delete pod "${pod}" --wait=false

# A pool at its minimum keeps its nodes: there the test ends with the pod
minimum=$(python3 -c 'import json, sys; print(next((p.get("min_nodes", 0) for p in json.load(open(sys.argv[1]))["pools"] if p["id"] == sys.argv[2]), 0))' "${state_dir}/autoscaler/config.json" "${pool}")
if [ "$(kubectl get nodes -l "slurm.parallel.works/pool=${pool}" --no-headers 2> /dev/null | wc -l)" -le "${minimum:-0}" ]; then
    echo "::notice::Scaling works: the test pod ran on ${node} (${host}), the node of SLURM job ${job}. Pool ${pool} keeps at least ${minimum} nodes, so this one stays."
    exit 0
fi

budget=$(((autoscaling_idle_minutes + 10) * 60))
waited=0
while true; do
    state=$(squeue --noheader --jobs "${job}" --format '%T' 2> /dev/null)
    case "${state}" in PENDING | CONFIGURING | RUNNING | COMPLETING) ;; *) state="" ;; esac
    listed=$(kubectl get node "${node}" --no-headers 2> /dev/null | awk '{print $2}')
    echo "$(date) node ${node}: ${listed:-gone}; job ${job}: ${state:-over}"
    [ -z "${state}" ] && [ -z "${listed}" ] && break
    [ ${waited} -lt ${budget} ] || fail "Node ${node} (job ${job}) was not released within ${waited} s of the pod's end"
    sleep 15
    waited=$((waited + 15))
done

echo "::notice::Scaling works: the test pod made the autoscaler submit SLURM job ${job}, ran on its node ${node} (${host}), and the node was released ${waited} s after the pod was deleted."
