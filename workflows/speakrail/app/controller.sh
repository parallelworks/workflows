set -o pipefail
set -x

################################################################################
# Speakrail controller: checks the host, installs Speakrail and the chosen setup
# (models and container images), and writes the vLLM engine override that keeps
# vLLM's internal listeners on the loopback.
# Runs on: the login node, with internet access, before the start script.
#
# Inputs (inputs.sh): service_install_dir, service_setup, service_version
################################################################################

fail() {
    echo "::error title=Speakrail::$*"
    exit 1
}

home=${service_install_dir:-${HOME}/pw/software/speakrail}
app="${PW_PARENT_JOB_DIR}/workflows/speakrail/app"
setup=${service_setup:-nvidia-12b-24gb-highctx}
version=${service_version:-main}

[ "$(uname -s)-$(uname -m)" = "Linux-x86_64" ] || fail "Speakrail's NVIDIA setups run on x86_64 Linux; $(hostname) is $(uname -s)-$(uname -m)."
command -v docker >/dev/null 2>&1 || fail "Speakrail runs its engines in Docker, which is not installed on $(hostname)."
docker info >/dev/null 2>&1 || fail "Docker is installed on $(hostname), but $(id -un) cannot reach it; add the user to the docker group."
docker info --format '{{json .Runtimes}}' | grep -q nvidia || fail "Docker on $(hostname) has no NVIDIA runtime; install the NVIDIA Container Toolkit."
nvidia-smi --query-gpu=index,name,memory.total,memory.used --format=csv,noheader \
    || fail "nvidia-smi failed on $(hostname). After a driver update this is usually a library and kernel module mismatch, fixed by reloading the nvidia modules or rebooting."

echo "::group::Install Speakrail"
if [ ! -x "${home}/bin/speakrail" ]; then
    mkdir -p "$(dirname "${home}")"
    curl -fsSL "https://raw.githubusercontent.com/speakrail/speakrail/${version}/install.sh" -o install-speakrail.sh \
        || fail "could not download Speakrail's installer for version ${version}"
    SPEAKRAIL_BRANCH=${version} sh install-speakrail.sh --yes --home "${home}" --config "${setup}" --no-modify-path \
        || fail "the Speakrail installer failed; its output is above"
else
    "${home}/bin/speakrail" install --yes --config "${setup}" --no-modify-path \
        || fail "speakrail install --config ${setup} failed; its output is above"
fi
git -C "${home}/app" log -1 --format='Speakrail commit %h (%cs) %s' || true
echo "::endgroup::"

echo "::group::Keep vLLM's internal listeners on the loopback"
shim_dir=${home}/pw-shim
image=$(sed -n 's/^image = "\(.*\)".*/\1/p' "${home}/app/engines/llm/vllm-docker/engine.toml" | head -1)
[ -n "${image}" ] || fail "no image in ${home}/app/engines/llm/vllm-docker/engine.toml"
mkdir -p "${shim_dir}"
cmp -s "${app}/loopback_listen.c" "${shim_dir}/loopback_listen.c" || cp "${app}/loopback_listen.c" "${shim_dir}/"
if [ ! -f "${shim_dir}/loopback_listen.so" ] || [ "${shim_dir}/loopback_listen.c" -nt "${shim_dir}/loopback_listen.so" ] \
        || [ "$(cat "${shim_dir}/image" 2>/dev/null)" != "${image}" ]; then
    docker run --rm --user "$(id -u):$(id -g)" --entrypoint gcc -v "${shim_dir}:/pw-shim" "${image}" \
        -shared -fPIC -O2 -o /pw-shim/loopback_listen.so /pw-shim/loopback_listen.c -ldl \
        || fail "could not compile the loopback shim in ${image}"
    echo "${image}" > "${shim_dir}/image"
fi
"${home}/venv/bin/python" -I "${app}/engines.py" override "${home}" "${home}/pw-engines" "${shim_dir}" \
    || fail "could not write the vLLM engine override"
echo "::endgroup::"
