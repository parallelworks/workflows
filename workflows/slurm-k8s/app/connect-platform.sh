#!/bin/bash
# Connects the cluster to its registration on the platform. The platform issues
# tokens for a cluster under the ID it gave it at registration, so this finds the
# registration, makes that ID the audience the API server accepts, and then checks
# both directions: a token of this run is accepted by the API server, and the
# platform reaches the API server at the registered endpoint.
#
# For an organization administrator who asked for it, the registration is this
# workflow's to keep: it is created under a name made of the SLURM cluster's and
# its owner's, and an endpoint or CA certificate that is another cluster's is
# replaced. Otherwise the run connects to the registration it was given and
# changes nothing in it.
#
# A run that asked for the connection fails when the platform has not reached the
# cluster by the time limit, and says what kept it out. Kubernetes stays: the next
# run finds it and only has the connection left to make.
set -o pipefail
cd "${PW_PARENT_JOB_DIR:-${PWD}}"
source inputs.sh
source workflows/slurm-k8s/app/lib.sh
source "${state_dir}/cluster.env"

register=false
name=${platform_cluster_name}
cluster_id=${platform_cluster_id}
if [ "${platform_register}" == "true" ]; then
    register=true
    name=$(registration_name)
    cluster_id=""
fi
timeout_minutes=${platform_timeout_minutes:-10}
deadline=$(($(date +%s) + timeout_minutes * 60))
option="Create or update the Kubernetes cluster on ACTIVATE"
firewall="It connects from outside the cluster, so TCP port 6443 of the controller must be open to the platform: a firewall rule of the cluster's network."
again="Kubernetes stays on $(hostname -s): run this workflow again once that is put right."

fail() {
    echo "::error title=Error::$1"
    exit 1
}

out_of_time() {
    [ "$(date +%s)" -ge "${deadline}" ]
}

registered() {
    # prints "<id> <cpus>" of the platform's cluster with this name
    pw kube ls -o json 2> /dev/null | python3 -c '
import json, sys
for cluster in json.load(sys.stdin):
    if cluster.get("name") == sys.argv[1]:
        print(cluster["id"], cluster.get("cpus") or 0)
' "${name}" 2> /dev/null
}

# The code and the message of an answer in which the platform refused a call
refusal_code() {
    python3 -c 'import json, sys; print(json.load(sys.stdin).get("code", ""))' 2> /dev/null <<< "$1"
}

refusal_message() {
    local message
    message=$(python3 -c 'import json, sys; print(json.load(sys.stdin).get("message", ""))' 2> /dev/null <<< "$1")
    echo "${message:-it gave no reason}"
}

# The body of a call that creates the registration (the certificate as it is) or
# replaces its endpoint and certificate (the certificate in base64)
registration_body() {
    python3 -c '
import base64, json, sys
name, endpoint, ca_file, encoding = sys.argv[1:5]
certificate = open(ca_file).read()
if encoding == "base64":
    certificate = base64.b64encode(certificate.encode()).decode()
print(json.dumps({"name": name, "endpoint": endpoint, "caCert": certificate}))
' "${name}" "${api_url}" "${state_dir}/ca.crt" "$1"
}

# The kubeconfig the platform hands out carries the registered endpoint and CA
read_registration() {
    local config
    config=$(mktemp)
    # 'pw kube auth' writes it with the kubectl on the PATH, where RKE2's is not
    PATH="${rke2_data}/bin:${PATH}" KUBECONFIG=${config} pw kube auth "${name}" > /dev/null 2>&1
    registered_url=$(KUBECONFIG=${config} kubectl config view --raw -o jsonpath='{.clusters[0].cluster.server}' 2> /dev/null)
    registered_ca=$(KUBECONFIG=${config} kubectl config view --raw -o jsonpath='{.clusters[0].cluster.certificate-authority-data}' 2> /dev/null | base64 -d 2> /dev/null)
    rm -f "${config}"
}

# What the registration holds of another cluster; nothing when it is this one's
mismatch() {
    local stale=""
    [ -z "${registered_url}" ] || [ "${registered_url%/}" == "${api_url}" ] || stale="its endpoint is ${registered_url}"
    [ -z "${registered_ca}" ] || [ "$(openssl x509 -noout -fingerprint -sha256 <<< "${registered_ca}" 2> /dev/null)" == "$(openssl x509 -noout -fingerprint -sha256 -in "${state_dir}/ca.crt")" ] \
        || stale="${stale:+${stale} and }its CA certificate is another cluster's"
    echo "${stale}"
}

echo "::group::CA certificate of the API server"
cat "${state_dir}/ca.crt"
echo "::endgroup::"

if [ -z "${name}" ]; then
    if [ -n "${cluster_id}" ]; then
        [ "$(auth_config_audience)" == "${cluster_id}" ] || write_auth_config "${cluster_id}"
        echo "::notice::The API server accepts the platform's tokens for the cluster ID ${cluster_id}. With no Kubernetes cluster selected, nothing was checked: its registration must hold the endpoint ${api_url} and the CA certificate in ${state_dir}/ca.crt."
    else
        echo "::notice::This cluster is not connected to ${PW_PLATFORM_HOST}: the form selected no Kubernetes cluster and '${option}' was off."
    fi
    exit 0
fi

if [ "${register}" == "true" ]; then
    org=$(pw api -q '.organization' auth/session 2> /dev/null | head -n 1 | tr -d '"')
    [ -n "${org}" ] || fail "Could not read the organization of ${PW_USER} on ${PW_PLATFORM_HOST} (pw api auth/session), which registering the cluster needs"
    cluster_id=$(registered | cut -d ' ' -f 1)
    if [ -z "${cluster_id}" ]; then
        body=$(mktemp)
        registration_body pem > "${body}"
        answer=$(pw api -X POST --input "${body}" "organizations/${org}/kubernetes" 2> /dev/null)
        rm -f "${body}"
        cluster_id=$(python3 -c 'import json, sys; print(json.load(sys.stdin).get("id", ""))' 2> /dev/null <<< "${answer}")
        # A registration that appeared in between is the same one: the name is this cluster's
        [ -n "${cluster_id}" ] || cluster_id=$(registered | cut -d ' ' -f 1)
        [ -n "${cluster_id}" ] || fail "${PW_PLATFORM_HOST} did not create the Kubernetes cluster ${name} with the endpoint ${api_url}: $(refusal_message "${answer}")"
        echo "::notice::Created the Kubernetes cluster ${name} on ${PW_PLATFORM_HOST}, with the endpoint ${api_url} and this cluster's CA certificate."
    else
        echo "$(date) ${name} is already registered on ${PW_PLATFORM_HOST}"
    fi
fi

told=false
while [ -z "${cluster_id}" ]; do
    cluster_id=$(registered | cut -d ' ' -f 1)
    [ -n "${cluster_id}" ] && break
    out_of_time && fail "No Kubernetes cluster named ${name} is visible to ${PW_USER} on ${PW_PLATFORM_HOST} after ${timeout_minutes} minutes. An organization administrator registers it with the endpoint ${api_url} and the CA certificate in ${state_dir}/ca.crt (also in this job's log), or runs this workflow with '${option}' on; when it exists and you cannot see it, give its ID in the form."
    if [ "${told}" == "false" ]; then
        echo "::notice::Waiting for a Kubernetes cluster named ${name} on ${PW_PLATFORM_HOST}: register it with the endpoint ${api_url} and the CA certificate in ${state_dir}/ca.crt (also in this job's log). This run takes its ID from the registration."
        told=true
    fi
    sleep 30
done
echo "$(date) The platform's ID of ${name} is ${cluster_id}"

before=$(auth_config_audience)
if [ "${before}" != "${cluster_id}" ]; then
    write_auth_config "${cluster_id}"
    echo "$(date) The API server now accepts the platform's tokens for ${cluster_id}"
    # It accepts one ID at a time: another registration that pointed here stops working
    [ -z "${before}" ] || echo "::warning::The API server on $(hostname -s) accepted the platform's tokens for the cluster ID ${before} until now and accepts those of ${name} (ID ${cluster_id}) instead: a Kubernetes cluster registered on ${PW_PLATFORM_HOST} under the other ID no longer connects to it."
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
    out_of_time && break
    sleep 10
done
rm -f "${header}"
unset token
if [ -n "${whoami}" ]; then
    echo "$(date) The API server accepts this run's platform token as ${whoami}"
else
    echo "::warning::The API server does not accept a platform token for ${name} (ID ${cluster_id}): 'pw kube token ${name}' gave ${gave}. Check that the cluster ID is right and that ${USER} may use the cluster"
fi

read_registration
if [ -z "${registered_url}" ]; then
    echo "::notice::The registration of ${name} could not be read ('pw kube auth ${name}' gave no kubeconfig), so its endpoint and CA certificate were not compared with this cluster's."
fi
stale=$(mismatch)

if [ -n "${stale}" ] && [ "${register}" == "true" ]; then
    echo "::group::What the registration of ${name} held before this run replaced it"
    echo "endpoint: ${registered_url}"
    echo "${registered_ca}"
    echo "::endgroup::"
    body=$(mktemp)
    registration_body base64 > "${body}"
    told=false
    # The platform asks the new endpoint for its version under the new CA, with a
    # token of its own, before it stores them
    until answer=$(pw api -X PATCH --input "${body}" "organizations/${org}/kubernetes/${name}" 2> /dev/null); do
        code=$(refusal_code "${answer}")
        # No code is a call that got no answer from the platform, tried again like
        # the two refusals that time can cure
        case "${code}" in
            "" | kubernetes_cluster_unreachable | kubernetes_oidc_unauthorized) ;;
            *)
                rm -f "${body}"
                fail "${PW_PLATFORM_HOST} refused to set the endpoint ${api_url} and this cluster's CA certificate in the registration of ${name}: $(refusal_message "${answer}")"
                ;;
        esac
        if out_of_time; then
            rm -f "${body}"
            case "${code}" in
                kubernetes_cluster_unreachable) fail "The platform could not reach ${api_url} in ${timeout_minutes} minutes, so the registration of ${name} keeps what it held (${stale}). ${firewall} ${again}" ;;
                kubernetes_oidc_unauthorized) fail "The platform reached ${api_url} but the API server refused its token for ${timeout_minutes} minutes, so the registration of ${name} keeps what it held (${stale}): $(refusal_message "${answer}")" ;;
                *) fail "${PW_PLATFORM_HOST} did not answer the update of the registration of ${name} for ${timeout_minutes} minutes, so it keeps what it held (${stale})" ;;
            esac
        fi
        if [ "${told}" == "false" ]; then
            echo "::warning::${PW_PLATFORM_HOST} does not update the registration of ${name} yet (${stale}): $(refusal_message "${answer}") The run tries again for ${timeout_minutes} minutes in all. ${firewall}"
            told=true
        fi
        sleep 30
    done
    rm -f "${body}"
    echo "::notice::Updated the registration of ${name} on ${PW_PLATFORM_HOST}, where ${stale}: it now holds the endpoint ${api_url} and this cluster's CA certificate. Its ID is unchanged."
    stale=""
elif [ -n "${stale}" ]; then
    echo "::warning::The registration of ${name} on ${PW_PLATFORM_HOST} does not match this cluster: ${stale}. An organization administrator sets its endpoint to ${api_url} and its CA certificate to ${state_dir}/ca.crt (in this job's log), or runs this workflow with '${option}' on; this run goes on checking for ${timeout_minutes} minutes in all."
fi

told=false
while true; do
    cpus=$(registered | cut -d ' ' -f 2)
    if [ "${cpus:-0}" -gt 0 ] 2> /dev/null; then
        break
    fi
    if out_of_time; then
        if [ -n "${stale}" ]; then
            fail "The platform did not connect to ${name} in ${timeout_minutes} minutes because its registration does not match this cluster: ${stale}. An organization administrator sets its endpoint to ${api_url} and its CA certificate to ${state_dir}/ca.crt, or runs this workflow with '${option}' on. Kubernetes stays on $(hostname -s)."
        fi
        fail "The platform did not reach ${name} at ${api_url} in ${timeout_minutes} minutes. ${firewall} ${again}"
    fi
    if [ "${told}" == "false" ]; then
        echo "::notice::The platform does not reach ${name} yet. ${firewall} The run waits ${timeout_minutes} minutes in all."
        told=true
    fi
    sleep 15
done
echo "::notice::${name} is connected to ${PW_PLATFORM_HOST}: the platform reaches ${api_url} and sees ${cpus} CPUs. Kubernetes workflows can now run on it."
