#!/bin/bash
# Runs on the controller in a unit of its own, outside the step that started the
# cluster: once that step's script (main.sh) is gone, however it ended, the cluster
# goes too. A run that is cancelled removes it in its cleanup as well; whichever
# comes first does the work and the other finds nothing left. Without this, a run
# that ends with no cleanup (a workspace restart) would leave the workers running.
pid=$1
cd "${PW_PARENT_JOB_DIR}" || exit 1

while grep -qs "main.sh" "/proc/${pid}/cmdline"; do
    sleep 5
done
bash workflows/slurm-k8s/app/teardown.sh > k8s/teardown.guard.log 2>&1
