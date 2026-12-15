#!/bin/bash
# Runs on the controller node. On a node without Kubernetes it installs the control
# plane, its storage class and the autoscaler as services that start with the
# node: the cluster outlives this run, and is removed by a run with the action
# "remove". On a node that has it, it starts what is not running and gives the API
# server's certificate the node's present address, which is the repair after a
# stop and start of the SLURM cluster.
set -o pipefail
cd "${PW_PARENT_JOB_DIR:-${PWD}}"
source inputs.sh
source workflows/slurm-k8s/app/lib.sh

fail() {
    echo "::error title=Error::$1"
    exit 1
}

mode=$(cat mode 2> /dev/null)
now_private_ip=$(ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p')
[ -n "${now_private_ip}" ] || fail "Could not find the address of $(hostname -s) on the cluster's network"
# An address the form gives stays the cluster's until the form gives another: a
# later run that leaves the input empty keeps it. The SLURM cluster's own address
# is followed instead, since a stop and start can change it
now_api_address=${kubernetes_api_address:-${resource_ip}}
now_address_given=false
[ -z "${kubernetes_api_address}" ] || [ "${kubernetes_api_address}" == "${resource_ip}" ] || now_address_given=true

# In a file of its own, so that a new public address replaces it without touching
# the rest of the server's configuration
write_tls_san() {
    sudo install -d -m 755 /etc/rancher/rke2/config.yaml.d
    {
        echo "tls-san:"
        printf '  - %s\n' "${now_api_address}" "${now_private_ip}" "$(hostname -s)" | sort -u
    } | sudo tee /etc/rancher/rke2/config.yaml.d/tls-san.yaml > /dev/null
    sudo chmod 644 /etc/rancher/rke2/config.yaml.d/tls-san.yaml
}

# What later runs need of this one: the addresses, and the autoscaler's settings,
# which a cluster keeps from the run that installed it
write_cluster_env() {
    cat > "${state_dir}/cluster.env" <<HERE
api_url="https://${now_api_address}:6443"
api_address="${now_api_address}"
api_address_given="${now_address_given}"
private_ip="${now_private_ip}"
cluster_idle_minutes="${cluster_idle_minutes:-${autoscaling_idle_minutes}}"
cluster_node_start_timeout_minutes="${cluster_node_start_timeout_minutes:-${autoscaling_node_start_timeout_minutes}}"
HERE
}

wait_for_provider() {
    local waited=0
    until sudo ss -Htln "sport = :${provider_port}" | grep -q .; do
        [ ${waited} -lt 60 ] || return 1
        sleep 2
        waited=$((waited + 2))
    done
}

wait_for_api() {
    local waited=0
    until sudo "${rke2_data}/bin/kubectl" --kubeconfig /etc/rancher/rke2/rke2.yaml get --raw /readyz > /dev/null 2>&1; do
        [ ${waited} -lt 300 ] || return 1
        sleep 5
        waited=$((waited + 5))
    done
}

pool_names() {
    python3 -c 'import json, sys; print(", ".join("%s (up to %s nodes)" % (p.get("partition"), p.get("max_nodes")) for p in json.load(open(sys.argv[1]))))' "$1" 2> /dev/null
}

set -x

### A node that has the cluster: check and repair

if [ "${mode}" == "existing" ]; then
    remedy="Run this workflow with the action 'Remove the cluster', then again to create it anew"
    source "${state_dir}/cluster.env" 2> /dev/null \
        || fail "Kubernetes on $(hostname -s) has lost its files in ${state_dir}. ${remedy}"
    [ "${private_ip}" == "${now_private_ip}" ] \
        || fail "The address of $(hostname -s) on the cluster's network changed from ${private_ip} to ${now_private_ip}, which Kubernetes cannot follow. ${remedy}"
    if [ -z "${kubernetes_api_address}" ] && [ "${api_address_given}" == "true" ]; then
        now_api_address=${api_address}
        now_address_given=true
    fi

    sudo systemctl enable rke2-server > /dev/null 2>&1
    if ! systemctl is-active --quiet rke2-server; then
        echo "$(date) The RKE2 server is not running: starting it"
        sudo systemctl start rke2-server || {
            sudo journalctl -u rke2-server --no-pager -n 40
            fail "The RKE2 server on $(hostname -s) does not start (sudo journalctl -u rke2-server). ${remedy}"
        }
    fi
    if [ "${api_address}" != "${now_api_address}" ]; then
        echo "$(date) The API server's public address changed from ${api_address} to ${now_api_address}: its certificate gets the new one"
        write_tls_san
        sudo systemctl restart rke2-server || fail "The RKE2 server on $(hostname -s) did not restart with its new address (sudo journalctl -u rke2-server)"
    fi
    wait_for_api || fail "The Kubernetes API server on $(hostname -s) is not ready after 300 s (sudo journalctl -u rke2-server). ${remedy}"
    # RKE2 writes its admin's kubeconfig again when it renews that certificate
    if ! sudo cmp -s /etc/rancher/rke2/rke2.yaml "${KUBECONFIG}"; then
        sudo cat /etc/rancher/rke2/rke2.yaml > "${KUBECONFIG}" && chmod 600 "${KUBECONFIG}" \
            || fail "Could not renew ${KUBECONFIG} from RKE2's"
    fi
    kubectl wait --for=condition=Ready node/control-plane --timeout=300s \
        || fail "The controller node of the Kubernetes cluster on $(hostname -s) does not become Ready. ${remedy}"
    write_cluster_env

    # Stopped by the action "release", or by nothing a run knows of
    sudo systemctl enable ${provider_unit}.service > /dev/null 2>&1
    if ! systemctl is-active --quiet ${provider_unit}; then
        echo "$(date) The autoscaler's provider is not running: starting it"
        sudo systemctl start ${provider_unit}.service || {
            sudo journalctl -u ${provider_unit} --no-pager -n 40
            fail "The autoscaler's provider on $(hostname -s) does not start (sudo journalctl -u ${provider_unit}). ${remedy}"
        }
    fi
    # A unit that starts and dies a moment later still reads as started
    wait_for_provider || {
        sudo journalctl -u ${provider_unit} --no-pager -n 40
        fail "The autoscaler's provider on $(hostname -s) is not listening on port ${provider_port} (sudo journalctl -u ${provider_unit}). ${remedy}"
    }
    kubectl -n kube-system rollout status deployment/cluster-autoscaler --timeout=300s \
        || fail "The autoscaler of the Kubernetes cluster on $(hostname -s) is not available. ${remedy}"

    { set +x; } 2> /dev/null
    if ! python3 -c 'import json, sys; sys.exit(json.load(open(sys.argv[1])) != json.load(open(sys.argv[2])))' workers.json "${state_dir}/workers.json" 2> /dev/null; then
        echo "::warning::The Kubernetes cluster on $(hostname -s) keeps the worker pools it was created with: $(pool_names "${state_dir}/workers.json"). This run asked for: $(pool_names workers.json). To change them, run this workflow with the action 'Remove the cluster', then again."
    fi
    echo "$(date) Kubernetes was already on $(hostname -s), installed by run ${cluster_tag}: nothing was installed"
    exit 0
fi
[ "${mode}" == "install" ] || fail "The preflight left no decision for this run (mode '${mode}')"

### A node without it: install

selinux=false
[ "$(getenforce 2> /dev/null)" == "Enforcing" ] && selinux=true
case "$(uname -m)" in
    x86_64) arch=amd64 ;;
    aarch64) arch=arm64 ;;
    *) fail "RKE2 has no release for the $(uname -m) processor of $(hostname -s)" ;;
esac

sudo install -d -m 755 /etc/rancher /etc/rancher/rke2 "$(dirname "${owner_file}")"
# Claimed in one step: of two runs that both passed the preflight, the second stops
# here, and its cleanup finds the first one's name and leaves the cluster alone
printf 'run_slug=%s\nstate_dir=%s\nuser=%s\n' "${PW_RUN_SLUG}" "${state_dir}" "${USER}" \
    | sudo sh -c 'set -o noclobber; cat > "$1" && chmod 644 "$1"' sh "${owner_file}" \
    || fail "$(hostname -s) was taken by the Kubernetes cluster of run $(owner_slug) while this run started"

# Only now, with the node claimed: a run that lost the claim leaves no directory
# for the next one to take for a lost cluster's
mkdir -p "${state_dir}"/{bin,rpms,uninstall,workers,autoscaler/tls,autoscaler/gen} "${artifacts_dir}" "${volumes_dir}"
# The directory's mode keeps the token, the kubeconfig and the keys in it private. A
# umask would do it too, and would also reach what the installer writes as root
chmod 700 "${state_dir}"

# The release's install script, tarball and checksums: the controller and every
# worker install from this one download
release="https://github.com/rancher/rke2/releases/download/${kubernetes_version/+/%2B}"
curl -sfL --retry 3 "https://raw.githubusercontent.com/rancher/rke2/${kubernetes_version/+/%2B}/install.sh" -o "${artifacts_dir}/install.sh" \
    && curl -sfL --retry 3 "${release}/sha256sum-${arch}.txt" -o "${artifacts_dir}/sha256sum-${arch}.txt" \
    && curl -sfL --retry 3 "${release}/rke2.linux-${arch}.tar.gz" -o "${artifacts_dir}/rke2.linux-${arch}.tar.gz" \
    || fail "Could not download RKE2 ${kubernetes_version}: is the version right?"
# The teardown's copies of the uninstall scripts, for an installation cut short
# before it laid its own down
tar -xzf "${artifacts_dir}/rke2.linux-${arch}.tar.gz" -C "${state_dir}/uninstall" --strip-components=1 bin/rke2-uninstall.sh bin/rke2-killall.sh \
    || fail "The RKE2 ${kubernetes_version} tarball has no uninstall script"

sudo install -d -m 700 "${install_stage}" \
    && sudo install -m 600 "${artifacts_dir}/install.sh" "${artifacts_dir}/sha256sum-${arch}.txt" "${artifacts_dir}/rke2.linux-${arch}.tar.gz" "${install_stage}/" \
    || fail "Could not stage the RKE2 release in ${install_stage}"

if [ "${selinux}" == "true" ]; then
    # The tarball carries no SELinux policy. The workers install the same package
    # from the copy kept here, without the package repositories
    repo="https://rpm.rancher.io/rke2/stable/common/centos/$(rpm -E '%{rhel}')/noarch"
    location=$(dnf repoquery --quiet --repofrompath "rancher-rke2-common,${repo}" --repo rancher-rke2-common \
        --latest-limit 1 --location rke2-selinux 2> /dev/null | tail -n 1)
    policy=$(basename "${location}")
    [ -n "${location}" ] && curl -sfL --retry 3 "${location}" -o "${state_dir}/rpms/${policy}" \
        || fail "Could not download RKE2's SELinux policy (rke2-selinux) from ${repo}"
    if ! rpm -q rke2-selinux > /dev/null 2>&1; then
        sudo install -m 600 "${state_dir}/rpms/${policy}" "${install_stage}/${policy}" \
            && sudo dnf install -y "${install_stage}/${policy}" \
            || fail "Could not install RKE2's SELinux policy, which $(hostname -s) needs with SELinux enforcing"
    fi
fi
# The pod network's interfaces are not NetworkManager's to configure
if systemctl is-active --quiet NetworkManager && [ ! -e "${network_manager_conf}" ]; then
    sudo install -m 644 "${app_dir}/rke2-canal.conf" "${network_manager_conf}" \
        || fail "Could not write ${network_manager_conf}"
    sudo systemctl reload NetworkManager
fi

openssl rand -hex 32 > "${state_dir}/agent-token"
sudo install -m 600 "${state_dir}/agent-token" /etc/rancher/rke2/agent-token || fail "Could not write the workers' token"
write_auth_config "${platform_cluster_id}"

{
    echo 'write-kubeconfig-mode: "0600"'
    echo "node-name: control-plane"
    echo "node-ip: ${now_private_ip}"
    echo "advertise-address: ${now_private_ip}"
    echo "agent-token-file: /etc/rancher/rke2/agent-token"
    echo "selinux: ${selinux}"
    echo "cni: canal"
    # The storage class comes from manifests/storage.yaml, and nothing here serves
    # an ingress or takes volume snapshots
    echo "ingress-controller: none"
    echo "disable:"
    printf '  - %s\n' rke2-snapshot-controller rke2-snapshot-controller-crd rke2-snapshot-validation-webhook
    echo "kube-apiserver-arg:"
    echo "  - authentication-config=${auth_config}"
    # The second gives a pod that asks for a GPU the toleration of a GPU pool's taint
    echo "  - enable-admission-plugins=NodeRestriction,ExtendedResourceToleration"
} | sudo tee /etc/rancher/rke2/config.yaml > /dev/null
sudo chmod 644 /etc/rancher/rke2/config.yaml
write_tls_san

sudo env INSTALL_RKE2_ARTIFACT_PATH="${install_stage}" INSTALL_RKE2_TYPE=server sh "${install_stage}/install.sh" \
    && sudo test -x "${RKE2}" || fail "The RKE2 ${kubernetes_version} installation failed"
sudo rm -rf "${install_stage}"

# The API server's certificate authority is kept for the life of the controller's
# disk and given back to RKE2 before its first start, so a cluster removed and
# created again serves the certificate its registration on the platform already
# trusts. RKE2 creates the other authorities anew.
rke2_tls="${rke2_data}/server/tls"
if sudo test -s "${ca_store}/server-ca.key"; then
    sudo install -d -m 700 "${rke2_data}/server" "${rke2_tls}"
    sudo install -m 644 "${ca_store}/server-ca.crt" "${rke2_tls}/server-ca.crt"
    sudo install -m 600 "${ca_store}/server-ca.key" "${rke2_tls}/server-ca.key"
    sudo restorecon -R "${rke2_data}" 2> /dev/null
fi
# Without these values a DNS replica lands on the first worker and keeps it for ever
sudo install -d -m 700 "${rke2_data}/server" "${rke2_data}/server/manifests" \
    && sudo install -m 600 "${app_dir}/manifests/rke2-components.yaml" "${rke2_data}/server/manifests/slurm-k8s-components.yaml" \
    || fail "Could not give RKE2 the values of its packaged components"
# Enabled: the control plane comes back with the node after a stop and start of the
# SLURM cluster. The start returns once the API server answers: the first one
# downloads the control plane's images
sudo systemctl enable rke2-server || fail "Could not enable the RKE2 server"
sudo systemctl start rke2-server || {
    sudo journalctl -u rke2-server --no-pager -n 40
    fail "The RKE2 server did not start"
}

wait_for_api || fail "The Kubernetes API server was not ready within 300 s"
if ! sudo test -s "${ca_store}/server-ca.key"; then
    sudo install -d -m 700 "$(dirname "${ca_store}")" "${ca_store}"
    sudo install -m 600 "${rke2_tls}/server-ca.crt" "${rke2_tls}/server-ca.key" "${ca_store}/"
fi
sudo cat /etc/rancher/rke2/rke2.yaml > "${KUBECONFIG}"
chmod 600 "${KUBECONFIG}" "${state_dir}/agent-token"
sudo cat "${rke2_tls}/server-ca.crt" > "${state_dir}/ca.crt"
chmod 644 "${state_dir}/ca.crt"
waited=0
until kubectl get node control-plane > /dev/null 2>&1; do
    [ ${waited} -lt 120 ] || fail "The controller node did not register within ${waited} s"
    sleep 3
    waited=$((waited + 3))
done
kubectl wait --for=condition=Ready node/control-plane --timeout=300s || fail "The controller node did not become Ready"

# RKE2 installs its packaged components with jobs that tolerate no taint, so the node
# is kept for the cluster's own services only once they are through: a job left
# waiting would make the autoscaler start a worker for it
waited=0
while true; do
    unfinished=$(kubectl -n kube-system get jobs -o json | python3 -c 'import json, sys; print(" ".join(job["metadata"]["name"] for job in json.load(sys.stdin)["items"] if not job.get("status", {}).get("succeeded")))') \
        || unfinished="unknown, the API server did not list its jobs"
    [ -n "${unfinished}" ] || break
    [ ${waited} -lt 300 ] || fail "RKE2 did not install its packaged components within ${waited} s: ${unfinished}"
    sleep 5
    waited=$((waited + 5))
done
if [ "${kubernetes_schedule_on_controller}" != "true" ]; then
    kubectl taint node control-plane node-role.kubernetes.io/control-plane:NoSchedule --overwrite \
        || fail "Could not keep the controller node for the cluster's own services"
fi

### What a worker job, and the provider, read: nothing of the cluster runs from a run's directory

cp "${app_dir}/worker.sh" "${app_dir}/worker-guard.sh" "${app_dir}/rke2-canal.conf" "${state_dir}/"
cp "${app_dir}/autoscaler/provider.py" "${state_dir}/autoscaler/provider.py"
cp workers.json "${state_dir}/workers.json"
chmod 700 "${state_dir}/worker.sh"

### Storage and what the platform asks for

if [ "${selinux}" == "true" ]; then
    sudo chcon -t container_file_t "${volumes_dir}" || fail "Could not label ${volumes_dir} for the storage class"
fi
sed "s|__VOLUMES_DIR__|${volumes_dir}|" "${app_dir}/manifests/storage.yaml" | kubectl apply -f - \
    || fail "Could not install the storage class"
kubectl apply -f "${app_dir}/manifests/platform-rbac.yaml" || fail "Could not create the platform's role bindings"

### Autoscaler

# The node shapes of cloud partitions come from the platform; without them the
# pools fall back to what SLURM reports
pw cluster definition get "${resource_name}" > "${state_dir}/cluster-definition.json" 2> /dev/null
region=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get("region", ""))' "${state_dir}/cluster-definition.json" 2> /dev/null)
organization=$(pw api auth/whoami/organization 2> /dev/null | tr -d '"[:space:]')
if [ -n "${region}" ] && [ -n "${organization}" ] && [ -n "${PW_CSP}" ]; then
    pw api "organizations/${organization}/clouds/${PW_CSP}/regions/${region}/instance-types" > "${state_dir}/instance-types.json" 2> /dev/null
fi
python3 "${app_dir}/pools.py" render --workers workers.json --state-dir "${state_dir}" \
    --server-url "https://${now_private_ip}:9345" --job-prefix "${job_prefix}" \
    --address "127.0.0.1:${provider_port}" --kubectl "${rke2_data}/bin/kubectl" \
    --reserve-gpus "${kubernetes_reserve_gpu_nodes:-true}" \
    --definition "${state_dir}/cluster-definition.json" --catalog "${state_dir}/instance-types.json" \
    || fail "Could not prepare the worker pools"

if grep -q '"nvidia.com/gpu"' "${state_dir}/autoscaler/config.json"; then
    bash "${app_dir}/gpu-operator.sh" || exit 1
fi

provider_dir="${service_parent_install_dir:-${HOME}/pw/software}/slurm-k8s/provider"
requirements="${app_dir}/autoscaler/requirements.txt"
if ! cmp -s "${requirements}" "${provider_dir}/requirements.txt"; then
    rm -rf "${provider_dir}"
    mkdir -p "$(dirname "${provider_dir}")"
    python3 -m venv "${provider_dir}" || fail "Could not create the provider's Python environment"
    "${provider_dir}/bin/pip" install --quiet -r "${requirements}" || fail "Could not install grpcio for the autoscaler's provider"
    cp "${requirements}" "${provider_dir}/requirements.txt"
fi
"${provider_dir}/bin/python" -m grpc_tools.protoc -I "${app_dir}/autoscaler" \
    --python_out="${state_dir}/autoscaler/gen" --grpc_python_out="${state_dir}/autoscaler/gen" \
    externalgrpc.proto node.proto || fail "Could not generate the provider's gRPC code"

# The provider and the autoscaler authenticate each other: an open port would let
# any user of this node submit and cancel the worker jobs
tls="${state_dir}/autoscaler/tls"
openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=slurm-k8s-autoscaler" \
    -keyout "${tls}/ca.key" -out "${tls}/ca.crt" 2> /dev/null || fail "Could not create the provider's certificates"
for name in server client; do
    openssl req -newkey rsa:2048 -nodes -subj "/CN=${name}" -keyout "${tls}/${name}.key" -out "${tls}/${name}.csr" 2> /dev/null
    openssl x509 -req -in "${tls}/${name}.csr" -CA "${tls}/ca.crt" -CAkey "${tls}/ca.key" -CAcreateserial -days 3650 \
        -extfile <(echo "subjectAltName=IP:127.0.0.1") -out "${tls}/${name}.crt" 2> /dev/null \
        || fail "Could not create the provider's certificates"
done
cat > "${tls}/cloud-config" <<HERE
address: "127.0.0.1:${provider_port}"
key: /config/client.key
cert: /config/client.crt
cacert: /config/ca.crt
grpc_timeout: 30s
HERE

# Started as the real interpreter with the environment's packages on its path:
# under SELinux, systemd does not execute a file of a home directory. Enabled, and
# restarted whenever it ends: it comes back with the node and waits there for the
# API server and for SLURM
site_packages=$("${provider_dir}/bin/python" -c 'import sysconfig; print(":".join(sorted({sysconfig.get_path("purelib"), sysconfig.get_path("platlib")})))')
sudo tee /etc/systemd/system/${provider_unit}.service > /dev/null <<HERE
[Unit]
Description=SLURM provider of the Kubernetes Cluster Autoscaler (run ${PW_RUN_SLUG})
After=network-online.target remote-fs.target rke2-server.service
RequiresMountsFor=${state_dir}

[Service]
User=${USER}
Environment=PYTHONUNBUFFERED=1
Environment=GRPC_ENABLE_FORK_SUPPORT=0
Environment=PYTHONPATH=${state_dir}/autoscaler/gen:${site_packages}
Environment=PATH=${PATH}
ExecStart=$(readlink -f "${provider_dir}/bin/python") ${state_dir}/autoscaler/provider.py --config ${state_dir}/autoscaler/config.json
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
HERE
sudo chmod 644 /etc/systemd/system/${provider_unit}.service
sudo systemctl daemon-reload
sudo systemctl enable ${provider_unit}.service || fail "Could not enable the autoscaler's provider"
sudo systemctl start ${provider_unit}.service || fail "The autoscaler's provider did not start"
wait_for_provider || {
    sudo journalctl -u ${provider_unit} --no-pager -n 40
    fail "The autoscaler's provider is not listening on port ${provider_port}"
}

kubectl -n kube-system create secret generic cluster-autoscaler-provider \
    --from-file=cloud-config="${tls}/cloud-config" --from-file=ca.crt="${tls}/ca.crt" \
    --from-file=client.crt="${tls}/client.crt" --from-file=client.key="${tls}/client.key" \
    --dry-run=client -o yaml | kubectl apply -f - || fail "Could not store the autoscaler's certificate"
kubectl apply -f "${state_dir}/priority-expander.yaml" || fail "Could not set the pools' priorities"
sed -e "s|__AUTOSCALER_IMAGE__|${kubernetes_autoscaler_image}|" \
    -e "s|__IDLE_MINUTES__|${autoscaling_idle_minutes}|" \
    -e "s|__START_TIMEOUT_MINUTES__|${autoscaling_node_start_timeout_minutes}|" \
    "${app_dir}/manifests/cluster-autoscaler.yaml" | kubectl apply -f - || fail "Could not install the autoscaler"
if ! kubectl -n kube-system rollout status deployment/cluster-autoscaler --timeout=300s; then
    kubectl -n kube-system describe pods -l app=cluster-autoscaler | tail -n 30
    kubectl -n kube-system logs deployment/cluster-autoscaler --tail=30
    fail "The autoscaler did not start"
fi

write_cluster_env
{ set +x; } 2> /dev/null
echo "$(date) Kubernetes ${kubernetes_version} is installed on $(hostname -s); the API server is https://${now_api_address}:6443 and its CA certificate is ${state_dir}/ca.crt"
