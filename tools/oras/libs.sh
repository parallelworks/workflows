

download_oras(){
    if [ -x "${service_parent_install_dir}/tools/oras/oras" ]; then
        return
    fi
    VER="1.2.0"
    wget --no-check-certificate https://github.com/oras-project/oras/releases/download/v${VER}/oras_${VER}_linux_amd64.tar.gz || \
        { echo "::error title=Error::wget failed to download oras v${VER}"; exit 1; }
    if [ ! -f "oras_${VER}_linux_amd64.tar.gz" ]; then
        echo "::error title=Error::Failed to download oras v${VER}"
        exit 1
    fi
    mkdir -p ${service_parent_install_dir}/tools/oras
    tar -xvf oras_${VER}_linux_amd64.tar.gz -C ${service_parent_install_dir}/tools/oras
    chmod -R a+rX ${service_parent_install_dir}/tools/oras
    rm oras_${VER}_linux_amd64.tar.gz
}

# A pull holds the lock in its directory for as long as it runs, so a directory whose
# pull ran on this node and whose lock is free was left by a pull that died. For one
# from another node, or where the filesystem cannot lock, an hour without a write
# says the same.
oras_remove_dead_pulls(){
    local old
    for old in "$1"/.oras-pull-*/; do
        [ -d "${old}" ] || continue
        if [ "$(cat "${old}host" 2> /dev/null)" = "$(hostname)" ] \
           && timeout 10 flock -n "${old}lock" true 2> /dev/null; then
            rm -rf "${old}" 2> /dev/null || true
        elif [ -z "$(find "${old}" -mmin -60 -print -quit 2> /dev/null)" ]; then
            rm -rf "${old}" 2> /dev/null || true
        fi
    done
}

oras_pull_file(){
    repo=$1
    repo_path=$2
    host_path=$3
    local output_dir oras_bin anon_config pull_dir status=0
    output_dir=$(dirname ${host_path})
    oras_bin=${PW_PARENT_JOB_DIR}/tools/oras/oras
    # oras writes a file under its final name while it downloads, and the callers take
    # a file that is there for the whole image: a pull canceled or failed midway must
    # leave nothing there. So each pull downloads into a directory of its own beside
    # the destination and the finished files are moved in.
    mkdir -p "${output_dir}"
    oras_remove_dead_pulls "${output_dir}"
    if ! pull_dir=$(mktemp -d "${output_dir}/.oras-pull-XXXXXX"); then
        echo "::error title=Error::Cannot pull ${repo}: ${output_dir} is not writable"
        exit 1
    fi
    # Pull anonymously first: the packages are public by contract, and a stale
    # ghcr login left in ~/.docker/config.json makes the registry answer
    # "denied" for a package anonymous access serves fine. The stored
    # credentials remain the fallback for the rare private package.
    anon_config=$(mktemp)
    echo '{}' > "${anon_config}"
    (
        # The host is written only once the lock is held: see oras_remove_dead_pulls
        if flock -w 10 9 2> /dev/null; then
            hostname > "${pull_dir}/host"
        fi
        # ghcr.io intermittently answers "toomanyrequests" to anonymous pulls;
        # a short retry rides out the rate limit instead of failing the workflow
        for attempt in 1 2 3; do
            if ${oras_bin} pull --registry-config "${anon_config}" ${repo} -o "${pull_dir}/files" \
               || ${oras_bin} pull ${repo} -o "${pull_dir}/files"; then
                for item in "${pull_dir}/files"/* "${pull_dir}/files"/.[!.]*; do
                    [ -e "${item}" ] || continue
                    if [ -d "${item}" ] && [ -d "${output_dir}/${item##*/}" ]; then
                        cp -a "${item}/." "${output_dir}/${item##*/}/" && continue
                    else
                        mv -fT "${item}" "${output_dir}/${item##*/}" && continue
                    fi
                    echo "::error title=Error::Could not move ${item##*/} into ${output_dir}"
                    exit 2
                done
                exit 0
            fi
            [ "${attempt}" -lt 3 ] && sleep $((attempt * 5))
        done
        exit 1
    ) 9> "${pull_dir}/lock" || status=$?
    rm -rf "${pull_dir}" "${anon_config}"
    if [ "${status}" -eq 0 ]; then
        return 0
    fi
    if [ "${status}" -ne 2 ]; then
        echo "::error title=Error::oras pull failed for ${repo} after 3 attempts"
    fi
    exit 1
}
