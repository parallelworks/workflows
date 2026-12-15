# Shape: a service that lives with its run on a cluster

The jobs after preprocessing for a workflow that starts something on a cluster's
controller node which is not a web page behind a `pw` endpoint: a scheduler other
clients submit to (`workflows/start_gt_scheduler`). The run stays `running` for as
long as the service serves, and **cancelling the run is the teardown**.
`workflows/slurm-k8s` began in this shape and left it for a cluster that outlives
its run: why, and what replaced it, is the last section. There is no `script_submitter` and no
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
   it do work that depends on the service.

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
  process of root. A guard unit (`systemd-run`) that runs the teardown once the
  step's script is gone closes the gap: `slurm-k8s` had one while its cluster lived
  with its run, and each of its worker jobs still has one
  (`app/worker-guard.sh`); `start_gt_scheduler` documents the gap instead.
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

## When the service should outlive its run: installed on the node

A service others build on for days (a Kubernetes cluster with its workloads, its
namespaces, the software installed in it) should not end with the run that started
it: a cancel, or the launcher's workspace restarting, would take everyone's work
with it. `workflows/slurm-k8s` moved to this in December 2026.

- **The run installs, proves and ends.** The service runs as systemd units enabled
  at boot, with its files in a directory of its own (`~/pw/slurm-k8s`): nothing the
  service executes or reads may sit in a job directory, the scripts of its
  scheduler jobs included.
- **A mark of readiness decides the cleanup.** A step's `cleanup:` runs when its job
  ends, success included, so it removes the installation unless the mark is there,
  and the mark is written only after the evidence, by a step of the same job. A
  failure or a cancel before that leaves nothing; after it, the service stays.
- **Running the workflow again is the repair.** The preflight writes a mode to a
  file (install, existing) from the owner file and the mark. On a service that is
  there the run starts what is stopped, follows what changed outside it (the
  node's public address) and reports. It never reinstalls over a service that
  holds state: what it cannot repair it names, and asks for the removal.
- **The teardown is an action of the form** (`action: remove`), the jobs chosen by
  `if:` on it; a second action releases what the platform wants gone before it
  stops the cluster (the worker jobs). Write those conditions so that an input the
  CLI left out reads as the default (pitfalls).
- **What it costs.** No run shows the service's health, and nothing removes the
  service when its launcher goes away: the README has to say how it is removed,
  and what a stop and a destroy of the cluster do to it.
- **Tests.** Every run completes (`_test.endpoint: false`), `_test.verify` checks
  what the run left running, the remove action's test carries the leftover checks,
  and the tests of one cluster depend on their order. A test with nothing to check
  needs one `leftover_commands` entry, or the runner records `leftover:unchecked`.
