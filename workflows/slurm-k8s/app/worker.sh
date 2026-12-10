#!/bin/bash
# The batch script of one worker node: joins the node it runs on to the Kubernetes
# cluster as a k3s agent and holds the node for as long as the agent runs. The
# autoscaler's provider submits it as: sbatch ... worker.sh <state dir> <pool id>
set -o pipefail
state_dir=$1
pool=$2
node_name="slurm-${pool}-${SLURM_JOB_ID}"

fail() {
    echo "$(date) ERROR: $1"
    exit 1
}

echo "$(date) ${node_name}: job ${SLURM_JOB_ID} on $(hostname -s), partition ${SLURM_JOB_PARTITION}"
sudo -n true 2> /dev/null || fail "$(hostname -s) has no sudo without a password, which the k3s agent needs"

# The cleanup of a worker that held this node before runs in a unit of its own and
# may still be at it
waited=0
while systemctl list-units --all --no-legend 'slurm-k8s-guard-*' 2> /dev/null | grep -q .; do
    [ ${waited} -lt 180 ] || fail "The cleanup of the previous worker on $(hostname -s) is still running after ${waited} s"
    sleep 5
    waited=$((waited + 5))
done
[ -x /usr/local/bin/k3s-agent-uninstall.sh ] && sudo /usr/local/bin/k3s-agent-uninstall.sh > /dev/null 2>&1

# Read as the user and installed as root: root may be squashed on the shared filesystem
tmp=$(mktemp -d) || fail "No temporary directory"
cp "${state_dir}/bin/k3s" "${state_dir}/install.sh" "${state_dir}/agent-token" \
    "${state_dir}/agent-${pool}.yaml" "${state_dir}/worker-guard.sh" "${tmp}/" \
    || fail "Could not read the agent's files from ${state_dir}"

set -x
sudo mkdir -p /etc/rancher/k3s
sudo install -m 755 "${tmp}/k3s" /usr/local/bin/k3s
sudo install -m 600 "${tmp}/agent-token" /etc/rancher/k3s/agent-token
sudo install -m 600 "${tmp}/agent-${pool}.yaml" /etc/rancher/k3s/config.yaml
sudo install -m 700 "${tmp}/worker-guard.sh" /usr/local/sbin/slurm-k8s-worker-guard.sh

if [ "$(getenforce 2> /dev/null)" == "Enforcing" ]; then
    rpm -q k3s-selinux > /dev/null 2>&1 \
        || sudo dnf install -y --disablerepo='*' "${state_dir}"/rpms/k3s-selinux-*.rpm \
        || fail "Could not install the k3s SELinux policy on $(hostname -s)"
    sudo restorecon -v /usr/local/bin/k3s
    echo "selinux: true" | sudo tee -a /etc/rancher/k3s/config.yaml > /dev/null
    # The volumes of the default storage class are on the shared filesystem
    sudo setsebool virt_use_nfs on
fi

sudo env INSTALL_K3S_SKIP_DOWNLOAD=true INSTALL_K3S_SKIP_START=true INSTALL_K3S_SKIP_ENABLE=true \
    INSTALL_K3S_SKIP_SELINUX_RPM=true sh "${tmp}/install.sh" agent \
    --node-name "${node_name}" \
    --node-label "slurm.parallel.works/job-id=${SLURM_JOB_ID}" \
    --node-label "slurm.parallel.works/hostname=$(hostname -s)" \
    || fail "Could not set up the k3s agent"
rm -rf "${tmp}"

# From here on the node is cleaned up when this script is gone, however it ends
sudo systemd-run --quiet --collect --unit "slurm-k8s-guard-${SLURM_JOB_ID}" \
    /bin/bash /usr/local/sbin/slurm-k8s-worker-guard.sh $$ "${SLURM_JOB_ID}" \
    || fail "Could not start the cleanup guard"

sudo systemctl start k3s-agent || {
    sudo journalctl -u k3s-agent --no-pager -n 40
    fail "The k3s agent did not start"
}
{ set +x; } 2> /dev/null
echo "$(date) ${node_name}: k3s agent started"

trap 'echo "$(date) ${node_name}: job ended by SLURM"; exit 143' TERM INT HUP
while systemctl is-active --quiet k3s-agent; do
    sleep 15 &
    wait $!
done
sudo journalctl -u k3s-agent --no-pager -n 40
fail "The k3s agent on $(hostname -s) stopped"
