#!/bin/bash
################################################################################
# GitLab preprocessing, shared by every variant of the workflow
#
# Purpose: The two steps after Create Inputs, written once for every variant:
#          `controller` runs the controller of the mode (and, in gitlab mode,
#          of the container runtime) on the login node; `service-script`
#          assembles the script the submitter runs from inputs.sh, the
#          cleanup trap and the mode's start template, settles the name and
#          the address of the GitLab's session (a stopped session at that
#          address is started again), and publishes the script's path, the
#          SKIP_CLEANUP path, and the endpoint's name and health path, which
#          differ between the modes, through $OUTPUTS.
# Runs on: Controller node, from the job directory
# Called by: the preprocessing job's steps
#
# Required Environment Variables:
#   - mode: gitlab or runner
#   - container_runtime: gitlab-singularity or gitlab-docker (gitlab mode)
#   - service_name: the endpoint name prefix (gitlab mode)
#   - service_endpoint_name: optional; the endpoint's whole name, in place of
#     <service_name>-<run slug> (gitlab mode)
#   - OUTPUTS, PW_JOB_ID, PW_RUN_SLUG, PW_USER: the platform's
################################################################################

set -o pipefail
set -x

fold() {
    # fold <text>: a DNS label, which is also what an endpoint's name may be
    printf '%s' "$1" | tr '[:upper:]' '[:lower:]' \
        | sed 's/[^a-z0-9-]/-/g; s/-\{2,\}/-/g' | cut -c1-63 | sed 's/^-//; s/-$//'
}

lib=workflows/gitlab/lib
case "${mode}" in
    runner)
        controller="${lib}/runner-controller.sh"
        template="${lib}/runner-start-template.sh"
        # Not gitlab-...: the form of this mode lists the sessions named so as
        # the GitLabs to add runners to
        endpoint_name="ci-runners-${PW_RUN_SLUG}"
        health_path=/
        ;;
    *)
        controller="workflows/gitlab/${container_runtime}/controller.sh"
        template="workflows/gitlab/${container_runtime}/start-template.sh"
        if [ "${service_endpoint_name}" = "undefined" ]; then
            service_endpoint_name=""
        fi
        wanted_name=$(fold "${service_endpoint_name}")
        endpoint_name="${wanted_name:-${service_name:-gitlab}-${PW_RUN_SLUG}}"
        health_path=/users/sign_in
        ;;
esac

case "$1" in
    controller)
        # This script prepares the target host and always runs in the controller node
        cp inputs.sh "controller-${PW_JOB_ID}.sh"
        cat "${controller}" >> "controller-${PW_JOB_ID}.sh"
        bash "controller-${PW_JOB_ID}.sh"
        ;;
    service-script)
        sessions=$(PATH="${HOME}/pw:${PATH}" pw endpoints list 2>/dev/null)
        stale=""
        if [ "${mode}" != "runner" ]; then
            # GitLab builds its clone URLs and the OIDC redirect URI from its
            # address, so the subdomain is pinned, and the platform gives an
            # address to one session. A session whose host went away (its
            # cluster was stopped) stays listed as stopped for a day and keeps
            # the address: pw endpoints run under another name is refused it,
            # under the same name it takes the session over, with its address,
            # its sharing and its id. So this run takes the name of a stopped
            # session at its address, which is also the name runners on other
            # clusters find the GitLab by; when the form names the session
            # otherwise, the stopped one is deleted instead. A session that
            # is not stopped is somebody's GitLab
            subdomain=$(. ./inputs.sh > /dev/null 2>&1; printf '%s' "${service_subdomain}")
            if [ -z "${subdomain}" ] || [ "${subdomain}" = "undefined" ]; then
                subdomain="gitlab-${PW_USER}"
            fi
            subdomain=$(fold "${subdomain}")
            holder=$(printf '%s\n' "${sessions}" | awk -v host="https://${subdomain}." \
                '{ for (i = 2; i <= NF; i++) if (index($i, host) == 1) { print $1, $2; exit } }')
            if [ -n "${holder}" ] && [ "${holder#* }" != "stopped" ]; then
                echo "::error title=Error::https://${subdomain}.* is already served by the session ${holder%% *} (${holder#* }). Open that session, delete it with 'pw endpoints delete ${holder%% *}', or run again with another subdomain"
                exit 1
            fi
            if [ -n "${holder}" ] && { [ -z "${wanted_name}" ] || [ "${wanted_name}" = "${holder%% *}" ]; }; then
                endpoint_name=${holder%% *}
                echo "::notice::The stopped session ${endpoint_name} holds https://${subdomain}.*: this run starts it again, under its name and with its sharing"
            elif [ -n "${holder}" ]; then
                stale=${holder%% *}
            fi
            echo "export service_subdomain=\"${subdomain}\"" >> inputs.sh
        fi
        # pw endpoints run takes over a session of the same name, and the wait
        # job would take the answer of one that is serving for this run's
        named=$(printf '%s\n' "${sessions}" | awk -v name="${endpoint_name}" '$1 == name { print $2; exit }')
        if [ -n "${named}" ] && [ "${named}" != "stopped" ]; then
            echo "::error title=Error::A session named ${endpoint_name} is listed already (${named}). Delete it with 'pw endpoints delete ${endpoint_name}', or run again with another endpoint name"
            exit 1
        fi
        if [ "${mode}" != "runner" ] && [ "${endpoint_name#gitlab}" = "${endpoint_name}" ]; then
            echo "::warning::The session's name, ${endpoint_name}, does not start with gitlab: users who add their runners will not find this GitLab in their form's list"
        fi
        if [ -n "${stale}" ]; then
            if ! PATH="${HOME}/pw:${PATH}" pw endpoints delete "${stale}"; then
                echo "::error title=Error::The stopped session ${stale} holds https://${subdomain}.* and could not be deleted: delete it with 'pw endpoints delete ${stale}', or leave Endpoint name empty to start it again"
                exit 1
            fi
            echo "::notice::Deleted the stopped session ${stale}, which held https://${subdomain}.*: this run serves it as ${endpoint_name}"
        fi
        rm -f HOSTNAME SESSION_PORT job.ended job.started
        echo "export pw_endpoints_args=\"--name ${endpoint_name}\"" >> inputs.sh
        # This script starts the service
        cp inputs.sh "start-service-${PW_JOB_ID}.sh"
        # Write code common to all services
        cat <<'EOF' >> "start-service-${PW_JOB_ID}.sh"

cleanup() {
    trap - EXIT INT TERM HUP QUIT USR1 USR2 PIPE
    echo "::notice::Cleaning up..."
    if [ -f cancel.sh ]; then
        mv cancel.sh cancel.sh.submitted
        echo "echo Cleanup script was already executed" > cancel.sh
        bash cancel.sh.submitted
    fi
    kill -- -$$
}

trap cleanup EXIT INT TERM HUP QUIT USR1 USR2 PIPE

echo "::notice::Starting service"
EOF
        cat "${template}" >> "start-service-${PW_JOB_ID}.sh"
        {
            echo "ENDPOINT_NAME=${endpoint_name}"
            echo "HEALTH_PATH=${health_path}"
            echo "SCRIPT_PATH=${PWD}/start-service-${PW_JOB_ID}.sh"
            echo "SKIP_CLEANUP_PATH=${PWD}/SKIP_CLEANUP"
        } | tee -a "${OUTPUTS}"
        ;;
    *)
        echo "::error title=Error::preprocess.sh takes controller or service-script"
        exit 1
        ;;
esac
