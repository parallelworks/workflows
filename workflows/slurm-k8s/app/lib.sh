# Sourced by the scripts that run on the controller, from the run's directory.

run_dir="${PW_PARENT_JOB_DIR:-${PWD}}"
run_dir="${run_dir%/}"
app_dir="${run_dir}/workflows/slurm-k8s/app"

# On the shared filesystem: the worker jobs read the agent's files from it
state_dir="${run_dir}/k8s"
volumes_dir="${state_dir}/volumes"
export KUBECONFIG="${state_dir}/kubeconfig"

K3S=/usr/local/bin/k3s
# Which run the Kubernetes on this node belongs to. Outside k3s's own directories:
# it has to outlive an uninstall that did not finish, so that the next teardown,
# and the next run's preflight, still know there is something of that run to remove
owner_file=/var/lib/slurm-k8s/owner
auth_config=/etc/rancher/k3s/authentication.yaml
provider_unit=slurm-k8s-autoscaler
# Outlives a run on purpose (main.sh): the API server's certificate authority
ca_store=/var/lib/slurm-k8s/server-ca
provider_port=8086
job_prefix="k8s-${PW_RUN_SLUG}"

kubectl() {
    "${K3S}" kubectl "$@"
}

# Read with sudo, like the unit file in teardown.sh: neither depends on the mode
# an install happened to leave them with
owner_slug() {
    sudo sed -n 's/^run_slug=//p' "${owner_file}" 2> /dev/null
}

# The worker jobs of a run, one id per line. It fails when squeue does: an empty
# answer would read as no job left
worker_jobs() {
    local listed
    listed=$(squeue --noheader --user "${USER}" --format '%i %j') || return 1
    awk -v prefix="k8s-$1-" 'index($2, prefix) == 1 {print $1}' <<< "${listed}"
}

platform_issuer() {
    echo "https://${PW_PLATFORM_HOST}/api/oidc"
}

# The API server reads this file again whenever it changes, so the cluster's ID on the
# platform, which is the audience of the tokens the platform issues for it, is set and
# replaced without a restart. Usernames and groups arrive as the apiserver flags of the
# platform's documentation would deliver them.
write_auth_config() {
    local audience=$1 tmp
    tmp=$(mktemp)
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
    } > "${tmp}"
    sudo install -m 600 "${tmp}" "${auth_config}.new"
    sudo mv "${auth_config}.new" "${auth_config}"
    rm -f "${tmp}"
}

auth_config_audience() {
    sudo sed -n '/audiences:/{n;s/^[[:space:]]*-[[:space:]]*//;s/"//g;p}' "${auth_config}" 2> /dev/null
}
