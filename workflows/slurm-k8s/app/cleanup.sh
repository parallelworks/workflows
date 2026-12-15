#!/bin/bash
# The cleanup of the job that installs the cluster, which the platform runs when
# the job ends, success included. A cluster that got ready stays: it outlives its
# run. An installation this run began and did not finish (a failure, a cancel) is
# removed, so a run that did not make a cluster leaves nothing.
cd "${PW_PARENT_JOB_DIR:-${PWD}}"
source workflows/slurm-k8s/app/lib.sh
set -x

if [ "$(owner_slug)" != "${PW_RUN_SLUG}" ]; then
    exit 0
fi
if sudo test -e "${ready_file}"; then
    echo "Kubernetes stays on $(hostname -s): a run of this workflow with the action 'Remove the cluster' removes it"
    exit 0
fi
echo "The installation of Kubernetes on $(hostname -s) did not finish: removing it"
bash workflows/slurm-k8s/app/teardown.sh
