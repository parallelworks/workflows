# Sourced by the scripts that run on the controller, from the run's directory.

run_dir="${PW_PARENT_JOB_DIR:-${PWD}}"
run_dir="${run_dir%/}"
app_dir="${run_dir}/workflows/slurm-k8s/app"

# The cluster's own directory. Outside every run's: the cluster outlives the run
# that installed it. On the shared filesystem: the worker jobs read the agent's
# files from it
state_dir="${HOME}/pw/slurm-k8s"
volumes_dir="${state_dir}/volumes"
# The release's tarball, checksums and install script, for the controller and the workers
artifacts_dir="${state_dir}/artifacts"
export KUBECONFIG="${state_dir}/kubeconfig"

# Where the release's tarball installs
RKE2=/usr/local/bin/rke2
rke2_data=/var/lib/rancher/rke2
# Which run installed the Kubernetes on this node. Outside RKE2's own directories:
# it has to outlive an uninstall that did not finish, so that the next teardown,
# and the next run's preflight, still know there is something to remove
owner_file=/var/lib/slurm-k8s/owner
# Written once the cluster answered and the autoscaler reported its pools. A
# cluster with it is left alone by the run that made it and found by the next one;
# an installation without it did not finish, and is removed
ready_file=/var/lib/slurm-k8s/ready
auth_config=/etc/rancher/rke2/authentication.yaml
network_manager_conf=/etc/NetworkManager/conf.d/rke2-canal.conf
# In the file this workflow installs there, which is not RKE2's own package's
network_manager_mark="slurm-k8s workflow"
provider_unit=slurm-k8s-autoscaler
# Outlives a run on purpose (main.sh): the API server's certificate authority
ca_store=/var/lib/slurm-k8s/server-ca
# What root installs from, under a path the teardown knows: it waits for an
# installer that still runs from there, and removes the copy
install_stage=/var/lib/slurm-k8s/install
provider_port=8086
helm_version=v3.22.2

# RKE2 unpacks kubectl with its other binaries at the server's first start
kubectl() {
    "${rke2_data}/bin/kubectl" "$@"
}

helm() {
    "${state_dir}/bin/helm" "$@"
}

# Read with sudo, like the unit file in teardown.sh: neither depends on the mode
# an install happened to leave them with
owner_slug() {
    sudo sed -n 's/^run_slug=//p' "${owner_file}" 2> /dev/null
}

# The account that installed the cluster: its files are in that account's home
# directory and its worker jobs are that account's
owner_user() {
    sudo sed -n 's/^user=//p' "${owner_file}" 2> /dev/null
}

# The worker jobs are named after the run that installed the cluster, which is
# this run on a node without one
cluster_tag=$(owner_slug)
cluster_tag=${cluster_tag:-${PW_RUN_SLUG}}
job_prefix="k8s-${cluster_tag}"

# The worker jobs of a run, one id per line. It fails when squeue does: an empty
# answer would read as no job left
worker_jobs() {
    local listed
    listed=$(squeue --noheader --user "${USER}" --format '%i %j') || return 1
    awk -v prefix="k8s-$1-" 'index($2, prefix) == 1 {print $1}' <<< "${listed}"
}

# One registration on the platform per SLURM cluster, whoever launches the run: a
# cluster's name and its owner's are unique together, and a name nobody chose
# cannot be another cluster's by mistake
registration_name() {
    printf 'k8s%s-%s' "${resource_name}" "${resource_namespace:-${PW_USER}}" | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9-]/-/g'
}

platform_issuer() {
    echo "https://${PW_PLATFORM_HOST}/api/oidc"
}

# The API server reads this file again whenever it changes, so the cluster's ID on the
# platform, which is the audience of the tokens the platform issues for it, is set and
# replaced without a restart. Usernames and groups arrive as the apiserver flags of the
# platform's documentation would deliver them.
write_auth_config() {
    local audience=$1
    {
        echo "apiVersion: apiserver.config.k8s.io/v1"
        echo "kind: AuthenticationConfiguration"
        echo "anonymous:"
        echo "  enabled: false"
        if [ -z "${audience}" ]; then
            echo "jwt: []"
        else
            echo "jwt:"
            echo "  - issuer:"
            echo "      url: $(platform_issuer)"
            echo "      audiences:"
            echo "        - \"${audience}\""
            echo "    claimMappings:"
            echo "      username:"
            echo "        claim: sub"
            echo "        prefix: \"$(platform_issuer)#\""
            echo "      groups:"
            echo "        claim: groups"
            echo "        prefix: \"parallelworks:\""
        fi
    # Written in place: RKE2 mounts this one file into the API server's pod, where a
    # file moved over it would never show
    } | sudo tee "${auth_config}" > /dev/null
    sudo chmod 600 "${auth_config}"
}

auth_config_audience() {
    sudo sed -n '/audiences:/{n;s/^[[:space:]]*-[[:space:]]*//;s/"//g;p}' "${auth_config}" 2> /dev/null
}

# Removes RKE2 from this node with the release's own scripts: the copies main.sh
# took from the tarball, which are whole even when the installation was cut short,
# else the installed ones. Safe to repeat.
uninstall_rke2() {
    local copies=$1 log=${2:-/dev/null} scripts
    scripts=$(dirname "${RKE2}")
    if [ -s "${copies}/rke2-uninstall.sh" ] && [ -s "${copies}/rke2-killall.sh" ]; then
        scripts=${install_stage}/uninstall
        sudo install -d -m 700 "${install_stage}" "${scripts}"
        sudo install -m 700 "${copies}/rke2-uninstall.sh" "${copies}/rke2-killall.sh" "${scripts}/" || return 1
    fi
    sudo test -x "${scripts}/rke2-uninstall.sh" || return 0
    sudo "${scripts}/rke2-uninstall.sh" >> "${log}" 2>&1
}
