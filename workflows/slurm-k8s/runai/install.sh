#!/bin/bash
# Installs NVIDIA Run:ai, self-hosted, on a slurm-k8s cluster that prepare.sh has
# prepared: the control plane and the cluster's services on the controller node,
# then a project with one GPU and a training workload that has to run on a node a
# SLURM job provides.
#
# NOT RUN YET (December 2026): it was written from Run:ai's documentation without
# an NGC key to try it with. The two Helm installations follow the documented
# commands; everything through Run:ai's API (the token, the cluster's
# registration, the project, the workload) follows the API reference and is the
# part most likely to need a correction. Each step fails with what it got.
#
# The key goes to the controller in a file, never on a command line:
#
#   pw ssh <cluster> 'umask 077; cat > ~/.runai-ngc-key' < ~/.config/runai/ngc-api-key
#   pw ssh <cluster> 'bash -s -- ~/.runai-ngc-key admin@example.org' < workflows/slurm-k8s/runai/install.sh
#
# Arguments: the key's file, the administrator's email, and optionally the chart
# version of both installations (the repository's latest otherwise).
set -o pipefail
key_file=$1
admin=$2
version=$3
project=slurm
image=nvcr.io/nvidia/cuda:13.4.3-base-ubi9

fail() {
    echo "ERROR: $1" >&2
    exit 1
}

[ -s "${key_file}" ] && [ -n "${admin}" ] || fail "Usage: install.sh <file with the NGC API key> <administrator's email> [chart version]"
state_dir=$(sudo sed -n 's/^state_dir=//p' /var/lib/slurm-k8s/owner 2> /dev/null)
[ -n "${state_dir}" ] && [ -s "${state_dir}/kubeconfig" ] || fail "No slurm-k8s cluster runs on this node, or another account installed it"
export KUBECONFIG="${state_dir}/kubeconfig"
kubectl() { /var/lib/rancher/rke2/bin/kubectl "$@"; }
helm() { "${state_dir}/bin/helm" "$@"; }
domain=$(cat "${state_dir}/runai-domain" 2> /dev/null)
ca="${state_dir}/runai-ca.crt"
[ -n "${domain}" ] && kubectl -n runai-backend get secret runai-backend-tls > /dev/null 2>&1 || fail "Run prepare.sh first: the cluster has no certificate for Run:ai"
url="https://${domain}"
# A pod that asks for a fraction of a GPU has no GPU in its resources, so it gets
# no toleration for a GPU pool's taint
if grep -qs 'nvidia.com/gpu' "${state_dir}"/agent-*.yaml 2> /dev/null && grep -qs 'node-taint' "${state_dir}"/agent-*.yaml 2> /dev/null; then
    echo "WARNING: this cluster's GPU nodes are tainted (form option \"Keep GPU nodes for pods that ask for a GPU\"): workloads that ask for a fraction of a GPU cannot use them"
fi

work=$(mktemp -d)
trap 'rm -rf "${work}"' EXIT
chmod 700 "${work}"

# ---- what both charts pull with
python3 - "${key_file}" > "${work}/registry.json" <<'HERE' || fail "Could not read the key"
import base64, json, sys
key = open(sys.argv[1]).read().strip()
auth = base64.b64encode(("$oauthtoken:" + key).encode()).decode()
print(json.dumps({"auths": {"nvcr.io": {"username": "$oauthtoken", "password": key, "auth": auth}}}))
HERE
for namespace in runai-backend runai; do
    kubectl -n "${namespace}" create secret docker-registry runai-reg-creds --from-file=.dockerconfigjson="${work}/registry.json" \
        --dry-run=client -o yaml | kubectl apply -f - > /dev/null || fail "Could not create the secret ${namespace}/runai-reg-creds"
done
tr -d '\n' < "${key_file}" | helm repo add runai https://helm.ngc.nvidia.com/nvidia/runai --force-update --username '$oauthtoken' --password-stdin > /dev/null \
    || fail "The key does not open Run:ai's chart repository (helm.ngc.nvidia.com/nvidia/runai): it has to belong to an NGC organization entitled to Run:ai"
helm repo update runai > /dev/null
if [ -z "${version}" ]; then
    version=$(helm search repo runai/control-plane -o json | python3 -c 'import json, sys; print(json.load(sys.stdin)[0]["version"])') \
        || fail "Run:ai's chart repository lists no control-plane chart"
fi
echo "$(date) Installing Run:ai ${version} at ${url}"

# ---- on the controller node, which is tainted against everything else
placement() {
    cat <<HERE
global:
  customCA:
    enabled: true
  tolerations:
    - key: node-role.kubernetes.io/control-plane
      operator: Exists
      effect: NoSchedule
  affinity:
    nodeAffinity:
      requiredDuringSchedulingIgnoredDuringExecution:
        nodeSelectorTerms:
          - matchExpressions:
              - key: node-role.kubernetes.io/runai-system
                operator: Exists
HERE
}

# ---- the control plane
password_file="${state_dir}/runai-admin-password"
if [ ! -s "${password_file}" ]; then
    # Run:ai asks for a digit, both cases and one of its special characters
    # Without a final newline: curl sends the file as it is
    (umask 077; printf '%s' "Aa1=$(openssl rand -hex 12)" > "${password_file}")
fi
(
    umask 077
    placement > "${work}/control-plane.yaml"
    {
        echo "  domain: ${domain}"
        echo "  ingress:"
        echo "    ingressClass: haproxy"
        echo "tenantsManager:"
        echo "  config:"
        echo "    adminUsername: ${admin}"
        echo "    adminPassword: \"$(cat "${password_file}")\""
    } >> "${work}/control-plane.yaml"
)
helm upgrade -i runai-backend runai/control-plane --namespace runai-backend --version "${version}" \
    --values "${work}/control-plane.yaml" --wait --timeout 30m > "${work}/control-plane.log" 2>&1 \
    || { tail -n 30 "${work}/control-plane.log"; kubectl -n runai-backend get pods; fail "Run:ai's control plane did not install"; }
echo "$(date) The control plane is installed; the administrator is ${admin}, with the password in ${password_file}"

# ---- the API, as that administrator
api() {
    # $1: method, $2: path, $3: file with a JSON body (optional)
    local body=()
    [ -z "$3" ] || body=(-H 'Content-Type: application/json' --data "@$3")
    curl -sS --max-time 60 --cacert "${ca}" -X "$1" -H @"${work}/authorization" "${body[@]}" "${url}$2"
}
field() {
    # prints one field of the JSON on stdin, by a Python expression over "d";
    # items(d) is the list of a listing, whether it comes bare or under a key
    python3 -c '
import json, sys
d = json.load(sys.stdin)
def items(d):
    return d if isinstance(d, list) else next(v for v in d.values() if isinstance(v, list))
print(eval(sys.argv[1]))' "$1" 2> /dev/null
}
token=""
for attempt in $(seq 1 30); do
    token=$(curl -sS --max-time 30 --cacert "${ca}" -X POST "${url}/api/v2/token" \
        --data-urlencode 'grant_type=password' --data-urlencode "username=${admin}" --data-urlencode "password@${password_file}" | field 'd["access_token"]')
    [ -n "${token}" ] && break
    # The older route, should this version not take the form above
    python3 -c 'import json, sys; print(json.dumps({"grantType": "password", "username": sys.argv[1], "password": open(sys.argv[2]).read()}))' "${admin}" "${password_file}" > "${work}/token.json"
    token=$(curl -sS --max-time 30 --cacert "${ca}" -X POST "${url}/api/v1/token" -H 'Content-Type: application/json' --data "@${work}/token.json" | field 'd["accessToken"]')
    rm -f "${work}/token.json"
    [ -n "${token}" ] && break
    sleep 10
done
[ -n "${token}" ] || fail "Neither ${url}/api/v2/token nor /api/v1/token gave a token for ${admin}"
(umask 077; echo "Authorization: Bearer ${token}" > "${work}/authorization")
unset token

# ---- the cluster's registration, and its services
cluster_name=slurm-k8s
uuid=$(api GET /api/v1/clusters | field 'next(c["uuid"] for c in items(d) if c["name"] == "'"${cluster_name}"'")')
if [ -z "${uuid}" ]; then
    echo "{\"name\": \"${cluster_name}\", \"version\": \"${version}\"}" > "${work}/cluster.json"
    created=$(api POST /api/v1/clusters "${work}/cluster.json")
    uuid=$(field 'd["uuid"]' <<< "${created}")
    [ -n "${uuid}" ] || fail "Could not register the cluster with the control plane: ${created}"
fi
info=$(api GET "/api/v1/clusters/${uuid}/cluster-install-info?version=${version}&remoteClusterUrl=${url}")
(
    umask 077
    placement > "${work}/cluster.yaml"
    {
        echo "controlPlane:"
        echo "  url: ${url}"
        echo "  clientSecret: \"$(field 'd["clientSecret"]' <<< "${info}")\""
        echo "cluster:"
        echo "  uid: ${uuid}"
        echo "  url: ${url}"
        echo "clusterConfig:"
        echo "  global:"
        echo "    ingress:"
        echo "      ingressClass: haproxy"
    } >> "${work}/cluster.yaml"
)
grep -q 'clientSecret: ""' "${work}/cluster.yaml" && fail "The control plane gave no client secret for the cluster: ${info}"
helm upgrade -i runai-cluster runai/runai-cluster --namespace runai --create-namespace --version "${version}" \
    --values "${work}/cluster.yaml" --wait --timeout 30m > "${work}/cluster.log" 2>&1 \
    || { tail -n 30 "${work}/cluster.log"; kubectl -n runai get pods; fail "Run:ai's cluster services did not install"; }
echo "$(date) The cluster ${cluster_name} (${uuid}) is installed"

# ---- a project with one GPU, and a workload in it
pool=""
for attempt in $(seq 1 60); do
    pool=$(api GET "/api/v1/node-pools?filterBy=clusterId==${uuid}" | field 'json.dumps(next({"id": p["id"], "name": p["name"]} for p in items(d) if p.get("isDefault") or p["name"] == "default"))')
    [ -n "${pool}" ] && break
    sleep 10
done
[ -n "${pool}" ] || fail "The control plane lists no default node pool for the cluster: its services have not connected"
project_id=$(api GET "/api/v1/org-unit/projects?filterBy=name==${project}" | field 'next(p["id"] for p in items(d) if p["clusterId"] == "'"${uuid}"'")')
if [ -z "${project_id}" ]; then
    echo "{\"name\": \"${project}\", \"clusterId\": \"${uuid}\", \"resources\": [{\"nodePool\": ${pool}, \"gpu\": {\"deserved\": 1}}]}" > "${work}/project.json"
    created=$(api POST /api/v1/org-unit/projects "${work}/project.json")
    project_id=$(field 'd["id"]' <<< "${created}")
    [ -n "${project_id}" ] || fail "Could not create the project ${project}: ${created}"
fi
workload="gpu-check-$(date +%H%M%S)"
cat > "${work}/training.json" <<HERE
{"name": "${workload}", "projectId": "${project_id}", "clusterId": "${uuid}",
 "spec": {"image": "${image}", "command": "sh", "args": "-c 'nvidia-smi -L && sleep 60'",
          "compute": {"gpuDevicesRequest": 1}}}
HERE
created=$(api POST /api/v1/workloads/trainings "${work}/training.json")
workload_id=$(field 'd["workloadId"]' <<< "${created}")
[ -n "${workload_id}" ] || fail "Could not submit the workload: ${created}"
echo "$(date) Submitted the training workload ${workload} in project ${project}; a GPU node takes about six minutes to start"

node=""
for attempt in $(seq 1 120); do
    phase=$(api GET "/api/v1/workloads/trainings/${workload_id}" | field 'd.get("actualPhase") or d.get("phase")')
    node=$(kubectl -n "runai-${project}" get pods -o jsonpath='{.items[0].spec.nodeName}' 2> /dev/null)
    echo "$(date) workload ${phase:-?} on ${node:-no node yet}; worker jobs: $(squeue --noheader --user "${USER}" --format '%j:%T' | tr '\n' ' ')"
    case "${phase}" in Running | Completed) break ;; Failed) fail "The workload failed" ;; esac
    sleep 15
done
case "${phase}" in Running | Completed) ;; *) fail "The workload did not run: it is ${phase:-in no phase the API reports} on ${node:-no node}" ;; esac
[ -n "${node}" ] || fail "The workload got no node"
job=$(kubectl get node "${node}" -o jsonpath='{.metadata.labels.slurm\.parallel\.works/job-id}' 2> /dev/null)
[ -n "${job}" ] || fail "The workload ran on ${node}, which is not the node of a SLURM job"
kubectl -n "runai-${project}" logs --all-containers --tail=5 -l "workloadName=${workload}" 2> /dev/null \
    || kubectl -n "runai-${project}" logs --all-containers --tail=5 "$(kubectl -n "runai-${project}" get pods -o name | head -n 1)"
echo "$(date) Run:ai ran ${workload} on ${node}, the node of SLURM job ${job}. Sign in at ${url} as ${admin}"
