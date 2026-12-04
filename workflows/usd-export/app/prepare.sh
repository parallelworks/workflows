#!/bin/bash
# Usage: <form values> OUTPUTS=<file> prepare.sh <python-load-file>      (from the job directory)
#
# Preprocessing of every usd-export variant, one script so that the YAMLs differ only
# where the platform does. Everything the form can get wrong is checked here, on the
# login node, before anything is submitted: the paths, the exporter's Python (installed
# once, or the form's environment commands in <python-load-file>) and the exporter's own
# arguments, which export_usd.py --check validates with the imports it needs. Then it
# writes export.sh, the script the submitter runs, and publishes SCRIPT_PATH, EXIT_FILE
# and STAGE_FILE through $OUTPUTS. Environment, the form's values:
#   RESULTS_SOURCE, RESULTS_FORMAT, FOLLOW_MINUTES    the results group
#   STAGE_DIRECTORY, STAGE_COLUMNS, STAGE_FLOW        the stage group
#   INSTALL_DIR       where the exporter's Python is installed (default ~/pw/software)
#   RESOURCE_IP       the resource's login host: on a NOAA system an install directory left
#                     at its default moves to the cluster's shared software directory
#   SCHEDULER         true when the export is submitted to the scheduler
#   WALLTIME          the SLURM walltime of a submitted export; the following must fit in it
#   OUTPUTS           the file the workflow collects KEY=value outputs from
set -o pipefail
set -x

f_fail() {
    echo "::error title=Error::$1"
    exit 1
}

# A path as the form gives it. The step that rendered the value expanded ${HOME}, but a
# quoted ~ reaches here as typed
f_path() {
    case "$1" in
        undefined) ;;
        "~") printf '%s' "${HOME}" ;;
        "~/"*) printf '%s/%s' "${HOME}" "${1#\~/}" ;;
        *) printf '%s' "$1" ;;
    esac
}

# Seconds of a SLURM time limit (M, M:S, H:M:S, D-H, D-H:M, D-H:M:S); nothing when it is not one
f_seconds() {
    local t="$1" d=0 h=0 m=0 s=0
    if [[ "${t}" == *-* ]]; then
        d="${t%%-*}"
        t="${t#*-}"
        IFS=: read -r h m s <<< "${t}"
    else
        case "${t}" in
            *:*:*) IFS=: read -r h m s <<< "${t}" ;;
            *:*) IFS=: read -r m s <<< "${t}" ;;
            *) m="${t}" ;;
        esac
    fi
    local v
    for v in "${d}" "${h:-0}" "${m:-0}" "${s:-0}"; do
        [[ "${v}" =~ ^[0-9]+$ ]] || return 0
    done
    echo $(( 10#${d} * 86400 + 10#${h:-0} * 3600 + 10#${m:-0} * 60 + 10#${s:-0} ))
}

python_load="$1"
if [ -z "${OUTPUTS}" ] || ! [ -f "${python_load}" ]; then
    f_fail "usage: <form values> OUTPUTS=<file> prepare.sh <python-load-file>"
fi

results_source="$(f_path "${RESULTS_SOURCE}")"
stage_directory="$(f_path "${STAGE_DIRECTORY}")"
install_dir="$(f_path "${INSTALL_DIR}")"
follow_minutes="${FOLLOW_MINUTES:-0}"

if [ -z "${results_source}" ]; then
    f_fail "Results directory is empty: give a case directory or a directory of cases"
fi
case "${results_source}" in
    /*) ;;
    *) f_fail "The results directory must be an absolute path on the cluster (~ is your home directory), got '${results_source}'" ;;
esac
if ! [ -d "${results_source}" ]; then
    f_fail "The results directory ${results_source} does not exist on $(hostname)"
fi
if [ -z "${stage_directory}" ]; then
    f_fail "Stage directory is empty"
fi
case "${stage_directory}" in
    /*) ;;
    *) f_fail "The stage directory must be an absolute path on the cluster (~ is your home directory), got '${stage_directory}'" ;;
esac
if ! mkdir -p "${stage_directory}" 2> /dev/null || ! [ -w "${stage_directory}" ]; then
    f_fail "The stage directory ${stage_directory} cannot be created or written by $(id -un) on $(hostname)"
fi
results_source="$(realpath "${results_source}")"
stage_directory="$(realpath "${stage_directory}")"

# A submitted export that is still following when the walltime ends is killed, which
# fails the run after its designs were exported
if [ "${SCHEDULER}" = true ] && [[ "${follow_minutes}" =~ ^[0-9]+$ ]] && [ "${follow_minutes}" -gt 0 ]; then
    limit="$(f_seconds "${WALLTIME}")"
    if [ -n "${limit}" ] && [ "${limit}" -gt 0 ] && [ $(( follow_minutes * 60 )) -ge "${limit}" ]; then
        f_fail "The export keeps following for ${follow_minutes} minutes after the last case, which the walltime ${WALLTIME} cannot hold: raise the walltime or lower the minutes"
    fi
fi

if [ -n "${install_dir}" ]; then
    export service_parent_install_dir="${install_dir}"
fi
# NOAA home directories are small: an install directory left at its default goes to the
# cluster's shared software tree when this account can write there (probed by creating
# the directory: the trees are group- or ACL-writable and list as root-owned)
if [ -z "${install_dir}" ] || [ "${install_dir}" = "${HOME}/pw/software" ]; then
    shared=$(bash tools/utils/shared-software-dir.sh "${RESOURCE_IP}") || exit 1
    if [ -n "${shared}" ] && mkdir -p "${shared}/usd-export" 2> /dev/null; then
        export service_parent_install_dir="${shared}"
        echo "::notice::Installing under the shared software directory ${shared}"
    fi
fi
env_file="${PWD}/usd-env.sh"
bash tools/utils/prepare-env.sh "usd export tools" "${env_file}" \
    workflows/usd-export/app/install-usd-tools.sh python < "${python_load}" || exit 1

export_app="${PWD}/workflows/usd-export/app"
arguments=(
    --source "${results_source}"
    --stage-dir "${stage_directory}"
    --format "${RESULTS_FORMAT:-openfoam-naca}"
    --columns "${STAGE_COLUMNS:-4}"
    --follow-minutes "${follow_minutes}"
    --flow "${STAGE_FLOW:-best}"
)
# The exporter's own check of these arguments, in the Python the job will use
if ! (source "${env_file}" && python "${export_app}/export_usd.py" --check "${arguments[@]}"); then
    f_fail "The export's inputs were refused, or its Python lacks OpenUSD, VTK, NumPy or Pillow (the lines above say which); nothing was submitted"
fi

exit_file="${PWD}/export.exit"
summary_file="${PWD}/export.summary"
rm -f "${exit_file}" "${summary_file}"
{
    printf 'export_app=%q\n' "${export_app}"
    printf 'env_file=%q\n' "${env_file}"
    printf 'exit_file=%q\n' "${exit_file}"
    printf 'summary_file=%q\n' "${summary_file}"
    printf 'arguments=('
    printf ' %q' "${arguments[@]}"
    printf ' )\n'
    cat workflows/usd-export/app/export-template.sh
} > export.sh
chmod +x export.sh

echo "SCRIPT_PATH=${PWD}/export.sh" | tee -a "${OUTPUTS}"
echo "EXIT_FILE=${exit_file}" | tee -a "${OUTPUTS}"
echo "STAGE_FILE=${stage_directory}/study.usda" | tee -a "${OUTPUTS}"
