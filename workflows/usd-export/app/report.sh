#!/bin/bash
# After the submitter: fails the run when the export did not run to its end or failed,
# and otherwise reports what this run exported and what the stage holds. Environment:
# EXIT_FILE (export.summary, this run's counts, sits beside it), STAGE_FILE.
set -o pipefail
set -x
if ! [ -f "${EXIT_FILE}" ]; then
    echo "::error title=Error::No exit status recorded in ${EXIT_FILE}; the export did not run to its end (killed, walltime, node failure)"
    exit 1
fi
status=$(cat "${EXIT_FILE}")
if [ "${status}" != "0" ]; then
    echo "::error title=Error::The export exited with status ${status}; the job's run.<id>.out has the exporter's log"
    exit 1
fi
count() {
    sed -n "s/.*\"$1\": *\([0-9]*\).*/\1/p" "${EXIT_FILE%.exit}.summary" 2> /dev/null
}
exported=$(count exported)
if [ -z "${exported}" ] || [ "${exported}" -eq 0 ]; then
    echo "::error title=Error::The export ended with status 0 but reports no exported design (${EXIT_FILE%.exit}.summary)"
    exit 1
fi
echo "::notice title=Stage::This run exported ${exported} designs ($(count failed) cases failed in the solver, $(count pending) were not finished); ${STAGE_FILE} now holds $(count in_stage). Open it in the omniverse workflow's desktop (Stage to follow)"
flow_file="$(dirname "${STAGE_FILE}")/flow.usda"
if [ -f "${flow_file}" ]; then
    design=$(sed -n 's/^ *string design = "\(.*\)"$/\1/p' "${flow_file}" | head -1)
    echo "::notice title=Flow::${flow_file} animates ${design:-one design} in 3D; give it to the desktop as its stage"
fi
