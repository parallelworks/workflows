set -o pipefail
set -x

################################################################################
# Speakrail controller: checks the host, installs Speakrail and the chosen setup
# (models and container images), and writes the vLLM engine override that keeps
# vLLM's internal listeners on the loopback.
# Runs on: the login node, with internet access, before the start script.
#
# Inputs (inputs.sh): service_install_dir, service_setup, service_version,
#   service_studio_mcp_url, service_studio_model
################################################################################

fail() {
    echo "::error title=Speakrail::$*"
    exit 1
}

home=${service_install_dir:-${HOME}/pw/software/speakrail}
app="${PW_PARENT_JOB_DIR}/workflows/speakrail/app"
setup=${service_setup:-nvidia-12b-24gb-highctx}
# the Speakrail commit installed, which the patches below are made for and an ACTIVATE Studio's own install pins too
version=${service_version:-aba4e7d130e7f34cccf375523186401307f797b0}

[ "$(uname -s)-$(uname -m)" = "Linux-x86_64" ] || fail "Speakrail's NVIDIA setups run on x86_64 Linux; $(hostname) is $(uname -s)-$(uname -m)."
command -v docker >/dev/null 2>&1 || fail "Speakrail runs its engines in Docker, which is not installed on $(hostname)."
docker info >/dev/null 2>&1 || fail "Docker is installed on $(hostname), but $(id -un) cannot reach it; add the user to the docker group."
docker info --format '{{json .Runtimes}}' | grep -q nvidia || fail "Docker on $(hostname) has no NVIDIA runtime; install the NVIDIA Container Toolkit."
nvidia-smi --query-gpu=index,name,memory.total,memory.used --format=csv,noheader \
    || fail "nvidia-smi failed on $(hostname). After a driver update this is usually a library and kernel module mismatch, fixed by reloading the nvidia modules or rebooting."

echo "::group::Install Speakrail"
move=
# a commit is installed as it is, and an install at another commit moves to it; a branch or tag is for the first install only
if [[ "${version}" =~ ^[0-9a-f]{40}$ ]] && [ "$(git -C "${home}/app" rev-parse HEAD 2>/dev/null)" != "${version}" ]; then
    move=1
fi
if [ ! -x "${home}/bin/speakrail" ] || [ -n "${move}" ]; then
    if [ -n "${move}" ]; then
        # the installer clones a branch, or fetches a commit into the checkout it finds, so a first install gets
        # an empty one; an earlier run's patches come off, and are applied again below
        [ -d "${home}/app/.git" ] || git init -q "${home}/app" || fail "could not make ${home}/app"
        git -C "${home}/app" remote get-url origin >/dev/null 2>&1 \
            || git -C "${home}/app" remote add origin https://github.com/speakrail/speakrail.git
        git -C "${home}/app" rev-parse -q --verify HEAD >/dev/null && { git -C "${home}/app" checkout -q -f HEAD \
            || fail "could not take the workflow's patches off ${home}/app"; }
    fi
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

# the harness patches, on every run, in this order, each building on the one before:
#   studio.patch, the ask_studio tool (studio_tool.py next to the harness's other background tools, declared
#     in the harness); inert until the start script sets STUDIO_MCP_URL and STUDIO_MODEL
#   live-async.patch, background client tools on the live API (session.speakrail.async_tools, speakrail.interrupt),
#     which ACTIVATE Studio's voice mode needs: its requests run in the person's chat and can take minutes
#   session-proxy.patch, the live API also accepts the session proxy's signed token for the person who runs the
#     service (session_proxy.py), so a Studio on another computer needs no token of Speakrail's; inert until the
#     start script sets SPEAKRAIL_ACTIVATE_HOST and SPEAKRAIL_ACTIVATE_ENDPOINT
echo "::group::Patch the harness"
cp "${app}/studio_tool.py" "${home}/app/src/speakrail/harness/studio_tool.py"
cp "${app}/session_proxy.py" "${home}/app/src/speakrail/gateway/session_proxy.py"
# a patch no longer reverses once a later one has changed the same lines, so the last one that is in
# says which are left
patches="studio live-async session-proxy"
for p in session-proxy live-async studio; do
    if git -C "${home}/app" apply --reverse --check "${app}/${p}.patch" 2>/dev/null; then
        echo "the patches up to ${p}.patch are already applied"
        patches=${patches#*"${p}"}
        break
    fi
done
for p in ${patches}; do
    git -C "${home}/app" apply "${app}/${p}.patch" \
        || fail "${p}.patch does not apply to this Speakrail commit; the workflow needs updating for it"
    echo "applied ${p}.patch"
done
echo "::endgroup::"

if [ -n "${service_studio_mcp_url}" ]; then
    echo "::group::Check the Studio tool's model and key"
    [ -n "${service_studio_model}" ] || fail "answering from a Studio needs a model for its questions (Studio model)"
    # the run's own PW_API_KEY is revoked when the run completes, so the model calls need a key from the
    # form; no trace here, it would print the key
    { set +x; } 2>/dev/null
    [ "${STUDIO_API_KEY}" = "undefined" ] && STUDIO_API_KEY=
    [ -n "${STUDIO_API_KEY}" ] || fail "answering from a Studio needs an ACTIVATE API key (Account > Authentication > API keys): the run's own key stops working when the run completes"
    models=$(curl -fsS -m 30 -H "Authorization: Bearer ${STUDIO_API_KEY}" "https://${PW_PLATFORM_HOST#https://}/api/openai/v1/models") \
        || fail "the ACTIVATE API key does not authenticate on the AI gateway of ${PW_PLATFORM_HOST}"
    grep -qF "\"${service_studio_model}\"" <<<"${models}" \
        || fail "the AI gateway lists no model ${service_studio_model} for this key; pw ai models ls shows the ids"
    (umask 077 && printf 'export STUDIO_API_KEY=%q\n' "${STUDIO_API_KEY}" > "${PW_PARENT_JOB_DIR}/studio.env") \
        || fail "could not write ${PW_PARENT_JOB_DIR}/studio.env"
    echo "The key reaches ${service_studio_model} on the AI gateway"
    set -x
    echo "::endgroup::"
fi
