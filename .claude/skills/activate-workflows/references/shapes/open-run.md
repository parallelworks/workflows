# Shape: a service that lives with its run on a cluster

The jobs after preprocessing for a workflow that starts something on a cluster's
controller node which is not a web page behind a `pw` endpoint: a scheduler other
clients submit to (`workflows/start_gt_scheduler`), a Kubernetes control plane
(`workflows/slurm-k8s`). The run stays `running` for as long as the service serves,
and **cancelling the run is the teardown**. There is no `script_submitter` and no
`wait_for_endpoint`: one long step owns the service, and the scheduler jobs are the
service's own (its executors, its worker nodes), submitted by its loop or autoscaler.
The common part (preprocessing, paths, form, code delivery) is SKILL.md Step 2.

## The jobs

1. **preprocessing** ends with a **preflight** script that checks the cluster before
   anything is started or authorized (the tools, `sudo`, free ports, that the
   scheduler accepts the service's jobs with `sbatch --test-only`, and that no other
   instance runs there). A run that fails here has touched nothing.
2. **The service job**: one step whose `run:` starts the service and then stays in
   the foreground watching it, with `early-cancel: any-job-failed` and a step
   `cleanup:` that stops everything the run started. The watch loop ends the run in
   error after several checks without the service; it streams the service's log, so
   the job's log is the service's.
3. **A wait job** that completes on evidence that the service works (the scheduler's
   first sensing cycle, the autoscaler's report of every pool) and fails the run
   without it. It is what a test names in `_test.ready_job`. Further jobs that `need`
   it do work that depends on the service (`slurm-k8s`: the connection to the
   platform, an optional scaling test).

## The teardown

- **Only what the run started.** The service records whose it is (a session name, an
  owner file); a cleanup that finds another run's does nothing, and a second run
  on the cluster is refused in preflight without touching the first.
- **Every line safe to repeat**, behind a lock when two things can call it, and
  ending with a check that names what it could not remove in an `::error::`. Keep
  the owner mark until that check is clean: a second teardown must still know there
  is something to remove (2026-12-10: one that lost the mark reported a half-removed
  install as clean).
- **Do not rely on the cancel reaching the cluster.** A workspace restart ends a run
  with no cleanup at all, and a step's kill does not reach a systemd service or a
  process of root. `slurm-k8s` ties the service to the step with a guard unit
  (`systemd-run`) that runs the teardown once the step's script is gone, and each
  worker job has the same guard; `start_gt_scheduler` documents the gap instead.
- **Scheduler jobs last longer than the service that submitted them** unless
  something cancels them: the teardown does, by name, after stopping the submitter,
  and a failed `squeue` must not read as "no jobs". A job should also end by itself
  when the service is gone.

## The test

- `_test.endpoint: false`, `_test.ready_job: <the wait job>` and `_test.scheduler:
  true`: pass = the job completes while the run is still `running`; the runner then
  cancels the run and checks the leftovers, so every pass also records a cancel.
- The runner's process check sees the user's processes only: for a service of root,
  add `leftover_commands` (`pgrep`, `systemctl list-unit-files`, directories,
  network interfaces).
- Cancel tests at the moments a cancel is most likely to leave something: during the
  installation (`cancel_when: pgrep -f '[i]nstall.sh'`) and with scheduler jobs
  running. A failure-path test for an input preflight refuses.
