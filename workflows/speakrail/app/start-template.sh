set -o pipefail

################################################################################
# Speakrail start script: picks free loopback ports for the setup's engines,
# checks the host with speakrail doctor, then runs Speakrail in the foreground
# behind a pw endpoint on the port it chose for the web page.
# Runs on: the login node, or a compute node when submitted to the scheduler.
#
# Inputs (inputs.sh): pw_endpoints_args, service_install_dir, service_setup,
#   service_voice, service_home_city, service_home_timezone, service_subdomain,
#   service_studio_mcp_url, service_studio_model, service_port
################################################################################

home=${service_install_dir:-${HOME}/pw/software/speakrail}
app="${PW_PARENT_JOB_DIR}/workflows/speakrail/app"
setup=${service_setup:-nvidia-12b-24gb-highctx}
export SPEAKRAIL_HOME=${home}
export SPEAKRAIL_ENGINES_PATH=${home}/pw-engines

# speakrail run stops its containers one by one on SIGTERM, and pw endpoints run kills the tree
# before the last ones are down; their docker run clients are in sessions of their own, so the
# containers that mount this install are stopped here by name
cat > cancel.sh <<EOF
SPEAKRAIL_HOME=${home} ${home}/bin/speakrail stop
for c in \$(docker ps --format '{{.Names}}' --filter name=^speakrail-); do
    if docker inspect -f '{{range .Mounts}}{{.Source}} {{end}}' "\${c}" | grep -q "${home}/"; then
        docker stop -t 10 "\${c}"
    fi
done
EOF

set -x
# a fixed page port (service_port) lets an ACTIVATE Studio on this host reach the voice service
assignments=$("${home}/venv/bin/python" -I "${app}/engines.py" ports "${home}" "${setup}" "${service_port:-}") || {
    echo "::error title=Speakrail::could not assign the ports of setup ${setup}; the reason is above"
    exit 1
}
eval "${assignments}"

# shellcheck disable=SC2086  # engine_params is a list of --param flags
UI_PORT=${ui_port} "${home}/bin/speakrail" doctor --config "${setup}" ${engine_params} || {
    echo "::error title=Speakrail::speakrail doctor found a problem on $(hostname); its output is above"
    exit 1
}

# the Studio must answer from where Speakrail runs, which is a compute node when the job is scheduled
if [ -n "${service_studio_mcp_url}" ]; then
    curl -fsS -m 15 -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
        -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' "${service_studio_mcp_url}" | grep -q '"search_kb"' || {
        echo "::error title=Speakrail::the Studio at ${service_studio_mcp_url} did not list its library tools from $(hostname); check the address and that the Studio's MCP access is on (Settings, MCP access)"
        exit 1
    }
fi

# the endpoint's name, as the platform's session proxy names it in the token it adds to a request
served_name=$(printf '%s' "${pw_endpoints_args}" | sed -n 's/.*--name[ =]\{1,\}\([^ ]*\).*/\1/p')

{
    echo '#!/bin/bash'
    printf 'export SPEAKRAIL_HOME=%q SPEAKRAIL_ENGINES_PATH=%q UI_HOST=127.0.0.1 UI_PORT=%q\n' "${home}" "${SPEAKRAIL_ENGINES_PATH}" "${ui_port}"
    [ -n "${service_voice}" ] && printf 'export VOICE=%q\n' "${service_voice}"
    [ -n "${service_home_city}" ] && printf 'export HOME_CITY=%q\n' "${service_home_city}"
    [ -n "${service_home_timezone}" ] && printf 'export HOME_TIMEZONE=%q\n' "${service_home_timezone}"
    # the live API accepts the person who runs this, as the session proxy vouches for them (session_proxy.py)
    if [ -n "${PW_USER}" ] && [ -n "${PW_PLATFORM_HOST}" ] && [ -n "${served_name}" ]; then
        printf 'export SPEAKRAIL_ACTIVATE_HOST=%q SPEAKRAIL_ACTIVATE_ENDPOINT=%q\n' "${PW_PLATFORM_HOST#https://}" "${PW_USER}/${served_name}"
    fi
    if [ -n "${service_studio_mcp_url}" ]; then
        printf 'export STUDIO_MCP_URL=%q STUDIO_MODEL=%q\n' "${service_studio_mcp_url}" "${service_studio_model}"
        # the controller's copy of the key from the form; read once, then deleted
        printf 'if [ -f %q ]; then . %q; rm -f %q; fi\n' "${PW_PARENT_JOB_DIR}/studio.env" "${PW_PARENT_JOB_DIR}/studio.env" "${PW_PARENT_JOB_DIR}/studio.env"
    fi
    printf 'exec %q run --config %q %s\n' "${home}/bin/speakrail" "${setup}" "${engine_params}"
} > launch-speakrail.sh
chmod +x launch-speakrail.sh
cat launch-speakrail.sh

if [ -n "${service_subdomain}" ]; then
    pw_endpoints_args="${pw_endpoints_args} --subdomain ${service_subdomain}"
fi

echo "::group::Start Service"
# --new-tab: the browser grants the microphone to a top-level page, not to one embedded in the platform's page
# shellcheck disable=SC2086
pw endpoints run ${pw_endpoints_args} --port "${ui_port}" --new-tab -- ./launch-speakrail.sh

if [ $? -ne 0 ]; then
    # pw endpoints run also returns non-zero when wait_for_endpoint cancels this job after a
    # successful launch; only a launch that never registered its endpoint is a failure
    if [ -n "${served_name}" ] && pw endpoints list 2>/dev/null | awk '{print $1}' | grep -qxF "${served_name}"; then
        echo "::notice::Endpoint ${served_name} served until this job was cancelled; exiting cleanly"
        exit 0
    fi
    echo "::error title=Error::pw endpoints command failed"
    exit 1
fi
echo "::endgroup::"
