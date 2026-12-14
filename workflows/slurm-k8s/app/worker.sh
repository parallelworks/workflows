#!/bin/bash
# The batch script of one worker node: joins the node it runs on to the Kubernetes
# cluster as an RKE2 agent and holds the node for as long as the agent runs. The
# autoscaler's provider submits it as: sbatch ... worker.sh <state dir> <pool id>
set -o pipefail
state_dir=$1
pool=$2
node_name="slurm-${pool}-${SLURM_JOB_ID}"
# Root's own files on the node, for the guard and for the worker that comes next
stage=/var/lib/slurm-k8s
network_manager_conf=/etc/NetworkManager/conf.d/rke2-canal.conf

fail() {
    echo "$(date) ERROR: $1"
    exit 1
}

echo "$(date) ${node_name}: job ${SLURM_JOB_ID} on $(hostname -s), partition ${SLURM_JOB_PARTITION}"
sudo -n true 2> /dev/null || fail "$(hostname -s) has no sudo without a password, which the RKE2 agent needs"
case "$(uname -m)" in aarch64) arch=arm64 ;; *) arch=amd64 ;; esac

# The cleanup of a worker that held this node before runs in a unit of its own and
# may still be at it
waited=0
while systemctl list-units --all --no-legend 'slurm-k8s-guard-*' 2> /dev/null | grep -q .; do
    [ ${waited} -lt 180 ] || fail "The cleanup of the previous worker on $(hostname -s) is still running after ${waited} s"
    sleep 5
    waited=$((waited + 5))
done
if sudo test -x "${stage}/rke2-uninstall.sh"; then
    sudo "${stage}/rke2-uninstall.sh" > /dev/null 2>&1
    ! sudo test -e /usr/local/bin/rke2 && ! sudo test -e /var/lib/rancher/rke2 \
        || fail "What a previous worker left on $(hostname -s) could not be removed (${stage}/rke2-uninstall.sh)"
fi

# Read as the user and installed as root: root may be squashed on the shared filesystem
tmp=$(mktemp -d) || fail "No temporary directory"
cp "${state_dir}/artifacts/install.sh" "${state_dir}/artifacts/sha256sum-${arch}.txt" "${state_dir}/artifacts/rke2.linux-${arch}.tar.gz" \
    "${state_dir}/agent-token" "${state_dir}/agent-${pool}.yaml" "${state_dir}/worker-guard.sh" "${state_dir}/rke2-canal.conf" "${tmp}/" \
    || fail "Could not read the agent's files from ${state_dir}"
cp "${state_dir}"/rpms/rke2-selinux-*.rpm "${tmp}/" 2> /dev/null
tar -xzf "${tmp}/rke2.linux-${arch}.tar.gz" -C "${tmp}" --strip-components=1 bin/rke2-uninstall.sh bin/rke2-killall.sh \
    || fail "The RKE2 tarball in ${state_dir}/artifacts has no uninstall script"
server=$(sed -n 's/^server: *"\{0,1\}https:\/\/\([^:"]*\).*/\1/p' "${tmp}/agent-${pool}.yaml")

set -x
# From here on the node is cleaned up when this script is gone, however it ends: the
# guard has the release's uninstall scripts, so an installation cut short goes too
sudo install -d -m 700 "${stage}"
# What NVIDIA's container toolkit installs on a GPU node is this worker's to remove
# only where the node's image did not bring it
sudo test -e /usr/local/nvidia || sudo touch "${stage}/remove-nvidia-toolkit"
sudo install -m 700 "${tmp}/rke2-uninstall.sh" "${tmp}/rke2-killall.sh" "${tmp}/worker-guard.sh" "${stage}/"
sudo systemd-run --quiet --collect --unit "slurm-k8s-guard-${SLURM_JOB_ID}" \
    /bin/bash "${stage}/worker-guard.sh" $$ "${SLURM_JOB_ID}" \
    || fail "Could not start the cleanup guard"

enforcing=false
if [ "$(getenforce 2> /dev/null)" == "Enforcing" ]; then
    enforcing=true
    # RKE2's policy from the copy the controller downloaded; the repositories only
    # for what it depends on, where the node lacks it
    if ! rpm -q rke2-selinux > /dev/null 2>&1; then
        sudo dnf install -y --disablerepo='*' "${tmp}"/rke2-selinux-*.rpm || sudo dnf install -y "${tmp}"/rke2-selinux-*.rpm \
            || fail "Could not install RKE2's SELinux policy on $(hostname -s)"
    fi
    # The volumes of the default storage class are on the shared filesystem
    sudo setsebool virt_use_nfs on
fi
if systemctl is-active --quiet NetworkManager && [ ! -e "${network_manager_conf}" ]; then
    sudo install -m 644 "${tmp}/rke2-canal.conf" "${network_manager_conf}" || fail "Could not write ${network_manager_conf}"
    sudo systemctl reload NetworkManager
fi

sudo install -d -m 755 /etc/rancher /etc/rancher/rke2 /etc/rancher/rke2/config.yaml.d
sudo install -m 600 "${tmp}/agent-token" /etc/rancher/rke2/agent-token
sudo install -m 600 "${tmp}/agent-${pool}.yaml" /etc/rancher/rke2/config.yaml
# The node is named after its job: SLURM hands the same hostname to later jobs, and
# RKE2 refuses a node whose name it knows with another node's password
sudo tee /etc/rancher/rke2/config.yaml.d/node.yaml > /dev/null <<HERE
node-name: ${node_name}
node-label+:
  - slurm.parallel.works/job-id=${SLURM_JOB_ID}
  - slurm.parallel.works/hostname=$(hostname -s)
selinux: ${enforcing}
HERE

sudo env INSTALL_RKE2_ARTIFACT_PATH="${tmp}" INSTALL_RKE2_TYPE=agent sh "${tmp}/install.sh" \
    || fail "Could not install the RKE2 agent"
rm -rf "${tmp}"

# Without waiting: the agent only reports itself started once it has reached the
# control plane, and the loop below is what gives up on one that is gone
sudo systemctl start --no-block rke2-agent || fail "Could not start the RKE2 agent"
{ set +x; } 2> /dev/null
echo "$(date) ${node_name}: RKE2 agent starting"

# The agent keeps trying for ever when the control plane is gone, and the job would
# hold its node for nothing: ten minutes without the API server's port end it. A
# minute without the agent ends it too; a shorter gap is a restart, which the GPU
# Operator's toolkit asks for on a new GPU node
trap 'echo "$(date) ${node_name}: job ended by SLURM"; exit 143' TERM INT HUP
unreachable=0
stopped=0
reported=""
while true; do
    state=$(systemctl is-active rke2-agent)
    case "${state}" in
        active | activating) stopped=0 ;;
        *) stopped=$((stopped + 1)) ;;
    esac
    [ ${stopped} -lt 4 ] || break
    if [ "${state}" != "${reported}" ]; then
        echo "$(date) ${node_name}: RKE2 agent ${state}"
        reported=${state}
    fi
    if timeout 5 bash -c "< /dev/tcp/${server}/6443" 2> /dev/null; then
        unreachable=0
    else
        unreachable=$((unreachable + 1))
        [ ${unreachable} -lt 40 ] || fail "The control plane at ${server}:6443 has not answered for 10 minutes"
    fi
    sleep 15 &
    wait $!
done
sudo journalctl -u rke2-agent --no-pager -n 40
fail "The RKE2 agent on $(hostname -s) stopped"
