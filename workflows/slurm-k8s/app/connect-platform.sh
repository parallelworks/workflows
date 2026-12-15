#!/bin/bash
# Connects the cluster to its registration on the platform. The platform issues
# tokens for a cluster under the ID it gave it at registration, so this waits for
# the registration, makes that ID the audience the API server accepts, and then
# checks both directions: a token of this run is accepted by the API server, and
# the platform reaches the API server at the registered endpoint. Nothing here
# fails the run: a cluster that is not connected yet still works.
set -o pipefail
cd "${PW_PARENT_JOB_DIR:-${PWD}}"
source inputs.sh
source workflows/slurm-k8s/app/lib.sh
source cluster.env
name=${platform_cluster_name}

registered() {
    # prints "<id> <cpus>" of the platform's cluster with this name
    pw kube ls -o json 2> /dev/null | python3 -c '
import json, sys
for cluster in json.load(sys.stdin):
    if cluster.get("name") == sys.argv[1]:
        print(cluster["id"], cluster.get("cpus") or 0)
' "${name}" 2> /dev/null
}

echo "::group::CA certificate of the API server"
cat "${state_dir}/ca.crt"
echo "::endgroup::"

if [ -z "${name}" ]; then
    if [ -n "${platform_cluster_id}" ]; then
        echo "::notice::The API server accepts the platform's tokens for the cluster ID ${platform_cluster_id}. With no cluster name, nothing was checked: the cluster must be registered with the endpoint ${api_url} and the CA certificate in ${state_dir}/ca.crt."
    else
        echo "::notice::This cluster is not connected to ${PW_PLATFORM_HOST}: the form named no Kubernetes cluster. To connect it, cancel the run and start one with the name; it prints the endpoint and the CA certificate to register."
    fi
    exit 0
fi

cluster_id=${platform_cluster_id}
told=false
while [ -z "${cluster_id}" ]; do
    cluster_id=$(registered | cut -d ' ' -f 1)
    [ -n "${cluster_id}" ] && break
    if [ "${told}" == "false" ]; then
        echo "::notice::Waiting for a Kubernetes cluster named ${name} on ${PW_PLATFORM_HOST}: register it with the endpoint ${api_url} and the CA certificate in ${state_dir}/ca.crt (also in this job's log). This run takes its ID from the registration."
        told=true
    fi
    sleep 30
done
echo "$(date) The platform's ID of ${name} is ${cluster_id}"

if [ "$(auth_config_audience)" != "${cluster_id}" ]; then
    write_auth_config "${cluster_id}"
    echo "$(date) The API server now accepts the platform's tokens for ${cluster_id}"
fi

# The API server reads the new audience within a minute or so of the file changing
# The token goes to curl in a file: a command line is readable by every user of the node
whoami=""
gave="no token"
header=$(mktemp)
for attempt in $(seq 1 30); do
    token=$(pw kube token "${name}" 2> /dev/null | python3 -c 'import json, sys; print(json.load(sys.stdin)["status"]["token"])' 2> /dev/null)
    if [ -n "${token}" ]; then
        gave="a token the API server refused"
        echo "Authorization: Bearer ${token}" > "${header}"
        whoami=$(curl -s --max-time 10 --cacert "${state_dir}/ca.crt" -H @"${header}" -H 'Content-Type: application/json' \
            -d '{"apiVersion":"authentication.k8s.io/v1","kind":"SelfSubjectReview"}' \
            "https://${private_ip}:6443/apis/authentication.k8s.io/v1/selfsubjectreviews" \
            | python3 -c 'import json, sys; user = json.load(sys.stdin)["status"]["userInfo"]; print(user["username"], "in groups", ", ".join(user.get("groups", [])))' 2> /dev/null)
        [ -n "${whoami}" ] && break
    fi
    sleep 10
done
rm -f "${header}"
unset token
if [ -n "${whoami}" ]; then
    echo "$(date) The API server accepts this run's platform token as ${whoami}"
else
    echo "::warning::The API server does not accept a platform token for ${name} (ID ${cluster_id}): 'pw kube token ${name}' gave ${gave}. Check that the cluster ID is right and that ${USER} may use the cluster"
fi

# The kubeconfig the platform hands out carries the registered endpoint and CA
registered_config=$(mktemp)
# 'pw kube auth' writes it with the kubectl on the PATH, where RKE2's is not
PATH="${rke2_data}/bin:${PATH}" KUBECONFIG=${registered_config} pw kube auth "${name}" > /dev/null 2>&1
registered_url=$(KUBECONFIG=${registered_config} kubectl config view --raw -o jsonpath='{.clusters[0].cluster.server}' 2> /dev/null)
registered_ca=$(KUBECONFIG=${registered_config} kubectl config view --raw -o jsonpath='{.clusters[0].cluster.certificate-authority-data}' 2> /dev/null | base64 -d 2> /dev/null)
rm -f "${registered_config}"
if [ -z "${registered_url}" ]; then
    echo "::notice::The registration of ${name} could not be read ('pw kube auth ${name}' gave no kubeconfig), so its endpoint and CA certificate were not compared with this cluster's."
fi
stale=""
[ -z "${registered_url}" ] || [ "${registered_url%/}" == "${api_url}" ] || stale="its endpoint is ${registered_url}"
[ -z "${registered_ca}" ] || [ "$(openssl x509 -noout -fingerprint -sha256 <<< "${registered_ca}" 2> /dev/null)" == "$(openssl x509 -noout -fingerprint -sha256 -in "${state_dir}/ca.crt")" ] \
    || stale="${stale:+${stale} and }its CA certificate is another cluster's"
if [ -n "${stale}" ]; then
    echo "::warning::The registration of ${name} on ${PW_PLATFORM_HOST} does not match this cluster: ${stale}. Set its endpoint to ${api_url} and its CA certificate to ${state_dir}/ca.crt (in this job's log); this run goes on checking."
fi

told=false
while true; do
    cpus=$(registered | cut -d ' ' -f 2)
    if [ "${cpus:-0}" -gt 0 ] 2> /dev/null; then
        break
    fi
    if [ "${told}" == "false" ]; then
        echo "::notice::The platform does not reach ${name} yet. It connects to ${api_url} from outside the cluster: TCP port 6443 of the controller must be open to it, and the registration's endpoint and CA certificate must be this cluster's."
        told=true
    fi
    sleep 30
done
echo "::notice::${name} is connected to ${PW_PLATFORM_HOST}: the platform reaches ${api_url} and sees ${cpus} CPUs. Kubernetes workflows can now run on it."
