################################################################################
# The way to a GitLab on another cluster (runner mode)
#
# Purpose: When the GitLab does not run on this login node, the runners reach
#          it through the platform: pw sessions connect relays a loopback
#          port of this node to the GitLab's port, for a session that is
#          shared with the user and whose owner allows connections from
#          scripts (the workflow serves GitLab with --allow-connect). The
#          user needs no access to the GitLab's cluster. The relay signs
#          every connection with the credential it was started with, for as
#          long as the runners live, so it cannot be the run's key, which
#          dies with the run: it is the API key of the form, or the pw
#          sign-in this host has of its own. The relay's port is open to
#          every user of this node like any loopback port, so the runner
#          never connects to it directly: the forwarder of the start script
#          does, and checks on every connection that the relay is still the
#          user's own process.
# Runs on: Controller node
# Called by: lib/runner-start-template.sh (sourced)
#
# Required Environment Variables:
#   - gitlab_url, gitlab_host: the GitLab's address and its host
#   - connect_key: the API key of the form (may be empty); never traced
#   - run_dir: this job's run/ directory (connect.pid, connect.log)
#   - gitlab_lib: the checked-out lib directory
#   - PW_USER, PW_API_KEY (runtime env): the run's user and key
################################################################################

# connect_find_session: sets connect_session to <owner>/<name> of the endpoint
# session that serves ${gitlab_host}, as the platform lists it for this user
connect_find_session() {
    local owner name status allow
    read -r owner name status allow <<< "$(pw sessions ls -o json 2>/dev/null | python3 -c '
import json, sys
host = sys.argv[1].lower()
try:
    sessions = json.load(sys.stdin) or []
except Exception:
    sessions = []
found = []
for s in sessions:
    if s.get("type") != "endpoint":
        continue
    served = {(u or "").split("://", 1)[-1].split("/", 1)[0].lower() for u in (s.get("domainName"), s.get("externalHref"))}
    if host in served:
        found.append(s)
found.sort(key=lambda s: s.get("status") != "running")
for s in found[:1]:
    print(s.get("user") or "-", s.get("name") or "-", s.get("status") or "-", "true" if s.get("allowConnect") else "false")
' "${gitlab_host}")"
    if [ -z "${owner}" ] || [ "${owner}" = "-" ] || [ "${name}" = "-" ]; then
        echo "::error title=Error::The platform lists no session at ${gitlab_url} for ${PW_USER}: its owner must share it with you or with a group of yours (a session that is only public is not enough)"
        return 1
    fi
    connect_session="${owner}/${name}"
    if [ "${status}" != "running" ]; then
        echo "::error title=Error::The GitLab session ${connect_session} is ${status}, not running: try again once ${gitlab_url} answers"
        return 1
    fi
    if [ "${allow}" != "true" ]; then
        echo "::error title=Error::The GitLab session ${connect_session} does not allow connections from scripts, which runners on another cluster need: ${owner} turns on 'Allow scripts to connect' in the session's share settings, or starts the GitLab again with the current version of this workflow"
        return 1
    fi
}

# connect_credential: sets connect_auth to key (the API key of the form) or
# host (this host's own pw sign-in), whichever belongs to the run's user
connect_credential() {
    local who
    set +x
    if [ -n "${connect_key}" ]; then
        who=$(PW_API_KEY="${connect_key}" pw auth whoami 2>/dev/null | head -n 1)
        set -x
        if [ -z "${who}" ]; then
            echo "::error title=Error::The ACTIVATE API key of the form does not authenticate on ${PW_PLATFORM_HOST}: create one under Account -> Authentication -> API keys"
            return 1
        fi
        if [ "${who}" != "${PW_USER}" ]; then
            echo "::error title=Error::The ACTIVATE API key of the form belongs to ${who}, not to ${PW_USER}, who launched this run"
            return 1
        fi
        connect_auth=key
        echo "::notice::The connection to ${gitlab_url} uses the API key of the form, which outlives this run: the runners lose the GitLab when the key expires"
        return 0
    fi
    set -x
    who=$(env -u PW_API_KEY pw auth whoami 2>/dev/null | head -n 1)
    if [ "${who}" = "${PW_USER}" ]; then
        connect_auth=host
        echo "::notice::The connection to ${gitlab_url} uses the pw sign-in of $(hostname), which outlives this run"
        return 0
    fi
    local found="has no pw sign-in of its own"
    if [ -n "${who}" ]; then
        found="is signed in to pw as ${who}, not as ${PW_USER}"
    fi
    echo "::error title=Error::${gitlab_url} is not served from $(hostname), and the connection to it must outlive this run, whose own key does not: $(hostname) ${found}. Give an ACTIVATE API key of yours in the form (Account -> Authentication -> API keys), or sign pw in on $(hostname) with 'pw auth'"
    return 1
}

# connect_start: starts the relay on a free loopback port of this node and
# sets connect_port. It belongs to the start script's process group and is
# killed with it, or by cancel.sh
connect_start() {
    connect_port=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')
    set +x
    if [ "${connect_auth}" = "key" ]; then
        PW_API_KEY="${connect_key}" pw sessions connect --port "${connect_port}" "${connect_session}" \
            > "${run_dir}/connect.log" 2>&1 < /dev/null &
    else
        env -u PW_API_KEY pw sessions connect --port "${connect_port}" "${connect_session}" \
            > "${run_dir}/connect.log" 2>&1 < /dev/null &
    fi
    echo $! > "${run_dir}/connect.pid"
    set -x
    local i
    for i in $(seq 1 60); do
        if [ "$(python3 "${gitlab_lib}/runner-service.py" listener-uid "${connect_port}")" = "$(id -u)" ]; then
            return 0
        fi
        if ! kill -0 "$(cat "${run_dir}/connect.pid")" 2>/dev/null; then
            break
        fi
        sleep 0.5
    done
    cat "${run_dir}/connect.log" 2>/dev/null
    echo "::error title=Error::pw sessions connect ${connect_session} did not open its port on $(hostname) (its output is above)"
    return 1
}

# connect_setup: everything above, in order. Sets connect_session and
# connect_port for the forwarder and the status page
connect_setup() {
    local help
    help=$(pw sessions connect --help 2>&1)
    if ! printf '%s' "${help}" | grep -q 'endpoint sessions'; then
        echo "::error title=Error::This pw client ($(pw version 2>/dev/null | head -n 1)) cannot relay a port to an endpoint session, which runners need to reach a GitLab on another cluster: update it (pw upgrade)"
        return 1
    fi
    connect_find_session || return 1
    connect_credential || return 1
    connect_start || return 1
    echo "::notice::${gitlab_url} is reached through pw sessions connect ${connect_session} on 127.0.0.1:${connect_port} of $(hostname)"
}
