#!/bin/bash
# Runs on the controller node for as long as the run does: installs the Kubernetes
# control plane, its storage class and the autoscaler, then watches them. They are
# stopped by this step's cleanup (teardown.sh), which is how a run is ended.
set -o pipefail
cd "${PW_PARENT_JOB_DIR:-${PWD}}"
source inputs.sh
source workflows/slurm-k8s/app/lib.sh

fail() {
    echo "::error title=Error::$1"
    exit 1
}

set -x
started=$(date '+%Y-%m-%d %H:%M:%S')
# The directory's mode keeps the token, the kubeconfig and the keys in it private. A
# umask would do it too, and would also reach what the installer writes as root
mkdir -p "${state_dir}"/{bin,rpms,uninstall,workers,autoscaler/tls,autoscaler/gen} "${artifacts_dir}" "${volumes_dir}"
chmod 700 "${state_dir}"

private_ip=$(ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p')
[ -n "${private_ip}" ] || fail "Could not find the address of $(hostname -s) on the cluster's network"
api_address=${kubernetes_api_address:-${resource_ip}}
api_url="https://${api_address}:6443"
selinux=false
[ "$(getenforce 2> /dev/null)" == "Enforcing" ] && selinux=true
case "$(uname -m)" in
    x86_64) arch=amd64 ;;
    aarch64) arch=arm64 ;;
    *) fail "RKE2 has no release for the $(uname -m) processor of $(hostname -s)" ;;
esac

### Control plane

sudo install -d -m 755 /etc/rancher /etc/rancher/rke2 "$(dirname "${owner_file}")"
# Claimed in one step: of two runs that both passed the preflight, the second stops
# here, and its cleanup finds the first one's name and leaves the cluster alone
printf 'run_slug=%s\nrun_dir=%s\n' "${PW_RUN_SLUG}" "${run_dir}" \
    | sudo sh -c 'set -o noclobber; cat > "$1" && chmod 644 "$1"' sh "${owner_file}" \
    || fail "$(hostname -s) was taken by the Kubernetes cluster of run $(owner_slug) while this run started"

# From here on the cluster is removed when this script is gone, however it ends
sudo systemd-run --quiet --collect --unit "slurm-k8s-guard-${PW_RUN_SLUG}" --uid "${USER}" \
    --setenv PW_PARENT_JOB_DIR="${run_dir}" --setenv PW_RUN_SLUG="${PW_RUN_SLUG}" \
    --setenv USER="${USER}" --setenv HOME="${HOME}" --setenv PATH="${PATH}" \
    /bin/bash "${app_dir}/guard.sh" $$ || fail "Could not start the cluster's cleanup guard"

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
    echo "node-ip: ${private_ip}"
    echo "advertise-address: ${private_ip}"
    echo "tls-san:"
    printf '  - %s\n' "${api_address}" "${private_ip}" "$(hostname -s)" | sort -u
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

sudo env INSTALL_RKE2_ARTIFACT_PATH="${install_stage}" INSTALL_RKE2_TYPE=server sh "${install_stage}/install.sh" \
    && sudo test -x "${RKE2}" || fail "The RKE2 ${kubernetes_version} installation failed"
sudo rm -rf "${install_stage}"

# The API server's certificate authority is kept for the life of the controller's
# disk and given back to RKE2 before its first start, so every run on one start of the
# SLURM cluster serves the certificate its registration on the platform already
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
# Returns once the API server answers: the first start downloads the control plane's images
sudo systemctl start rke2-server || {
    sudo journalctl -u rke2-server --no-pager -n 40
    fail "The RKE2 server did not start"
}

waited=0
until sudo "${rke2_data}/bin/kubectl" --kubeconfig /etc/rancher/rke2/rke2.yaml get --raw /readyz > /dev/null 2>&1; do
    [ ${waited} -lt 300 ] || fail "The Kubernetes API server was not ready within ${waited} s"
    sleep 5
    waited=$((waited + 5))
done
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

### What a worker job reads

cp "${app_dir}/worker.sh" "${app_dir}/worker-guard.sh" "${app_dir}/rke2-canal.conf" "${state_dir}/"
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
    --server-url "https://${private_ip}:9345" --job-prefix "${job_prefix}" \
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
# under SELinux, systemd does not execute a file of a home directory
site_packages=$("${provider_dir}/bin/python" -c 'import sysconfig; print(":".join(sorted({sysconfig.get_path("purelib"), sysconfig.get_path("platlib")})))')
sudo tee /etc/systemd/system/${provider_unit}.service > /dev/null <<HERE
[Unit]
Description=SLURM provider of the Kubernetes Cluster Autoscaler (run ${PW_RUN_SLUG})
After=rke2-server.service

[Service]
User=${USER}
Environment=PYTHONUNBUFFERED=1
Environment=GRPC_ENABLE_FORK_SUPPORT=0
Environment=PYTHONPATH=${state_dir}/autoscaler/gen:${site_packages}
Environment=PATH=${PATH}
ExecStart=$(readlink -f "${provider_dir}/bin/python") ${app_dir}/autoscaler/provider.py --config ${state_dir}/autoscaler/config.json
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
HERE
sudo chmod 644 /etc/systemd/system/${provider_unit}.service
sudo systemctl daemon-reload
sudo systemctl start ${provider_unit}.service || fail "The autoscaler's provider did not start"
waited=0
until sudo ss -Htln "sport = :${provider_port}" | grep -q .; do
    if [ ${waited} -ge 60 ]; then
        sudo journalctl -u ${provider_unit} --no-pager -n 40
        fail "The autoscaler's provider is not listening on port ${provider_port}"
    fi
    sleep 2
    waited=$((waited + 2))
done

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

cat > cluster.env <<HERE
api_url="${api_url}"
api_address="${api_address}"
private_ip="${private_ip}"
HERE
touch control-plane.started

# The loop below runs for the life of the cluster: no trace, so this step's log
# stays the autoscaler's
{ set +x; } 2> /dev/null
echo "$(date) Kubernetes ${kubernetes_version} is running on $(hostname -s); the API server is ${api_url} and its CA certificate is ${state_dir}/ca.crt"

# The follower runs as root, so only sudo can end it; teardown.sh does the same for
# one whose script was killed
stream_provider_log() {
    sudo journalctl -u ${provider_unit} --follow --no-pager --output cat "$@"
}
# The journal keeps the unit's lines of earlier runs
stream_provider_log --lines all --since "${started}" &
stream_pid=$!
trap 'sudo pkill -f "[j]ournalctl -u ${provider_unit} --follow"' EXIT

missed=0
checks=0
while true; do
    problem=""
    systemctl is-active --quiet rke2-server || problem="the RKE2 server is not running"
    systemctl is-active --quiet ${provider_unit} || problem="${problem:+${problem}, }the autoscaler's provider is not running"
    [ "$(owner_slug)" == "${PW_RUN_SLUG}" ] || problem="${problem:+${problem}, }the cluster no longer belongs to this run"
    if [ -z "${problem}" ]; then
        available=$(kubectl -n kube-system get deployment cluster-autoscaler -o jsonpath='{.status.availableReplicas}' 2> /dev/null)
        [ "${available:-0}" -ge 1 ] || problem="the autoscaler is not available"
    fi
    if [ -n "${problem}" ]; then
        missed=$((missed + 1))
        echo "$(date) ${problem} (check ${missed}/5)"
    else
        missed=0
    fi
    [ ${missed} -lt 5 ] || break

    if [ $((checks % 10)) -eq 0 ]; then
        echo "$(date) nodes: $(kubectl get nodes --no-headers 2> /dev/null | awk '{printf "%s(%s) ", $1, $2}'); worker jobs: $(squeue --noheader --user "${USER}" --format '%i:%j:%T' | grep -c ":${job_prefix}-")"
    fi
    checks=$((checks + 1))

    if ! kill -0 ${stream_pid} 2> /dev/null; then
        stream_provider_log --lines 0 &
        stream_pid=$!
    fi
    sleep 60
done

echo "::error title=Error::The Kubernetes cluster on $(hostname -s) stopped working: ${problem}"
sudo journalctl -u rke2-server --no-pager -n 20
sudo journalctl -u ${provider_unit} --no-pager -n 20
exit 1
