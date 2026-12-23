#!/bin/bash
# Copies what a run of general-ratings.yaml left on the cluster to this computer: the results page
# (with its one-file copy), the tool's own tables and report, each case's summary and pictures, and
# the plan. The endpoints stop with the cluster; these files do not. Not copied: solves/ (every
# solved hour, large) and the figures beside the tool's report. They are the private tool's
# results: keep them out of this repository and of any public place.
#   fetch-ratings.sh pw://<user>/<cluster> <run slug> <folder to make here>
set -e -o pipefail
resource="${1:?usage: fetch-ratings.sh pw://<user>/<cluster> <run slug> <folder>}"
run="${2:?the run slug}"
dest="${3:?the folder to copy into}"
mkdir -p "${dest}"
pw ssh "${resource}" "cd ~/pw/jobs/${run}/study && tar czf - site plan.json cases explorer \$(ls merged.json 2>/dev/null)" | tar xzf - -C "${dest}"
echo "${run}" > "${dest}/run.txt"
du -sh "${dest}" | cut -f1
