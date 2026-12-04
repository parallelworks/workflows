# Shape: a desktop session

The jobs after preprocessing for a workflow that opens a GUI application in one of the
platform's [desktop sessions](https://parallelworks.com/docs/run/sessions/desktops),
the kind the Sessions page starts. The run ends when the application reports ready; the
session outlives the run until `pw sessions stop <name>`. Copy
`workflows/omniverse/yamls/general-desktop.yaml` with `app/desktop-session.sh` and
`app/desktop-node.sh`, the only worked example. No KasmVNC container and no
`script_submitter`: the platform starts the desktop, on the login node or on a compute
node it schedules itself. The rule is in AGENTS.md, "Desktops"; the Isaac Sim facts are
in [../software/omniverse-isaac-sim.md](../software/omniverse-isaac-sim.md).

**What is proven** (2026-12-04): the login-node route up to the application's start,
its failure path and its cancel, on real runs. The compute-node route is written and
was checked two ways short of a run: against a session the platform had queued (its
record, its scheduler job, stopping it), and with the platform calls stubbed on a real
node (the display picked among three, the application started and stopped through the
worker). No scheduler was up to run it end to end, so read every compute-node
statement below as the design until `tests/general-desktop/*-compute.csv` has a
passing row.

## The jobs

1. **preprocessing** on the login node, as everywhere: checkout, `inputs.sh`, the
   controller, which checks the whole form and installs the application's launcher in
   the install directory. Everything that can be refused is refused here, before a
   session or a scheduler job exists.
2. **desktop**, one step on the login node (`app/desktop-session.sh`) with a step
   `cleanup:`:
   - It writes `cancel.sh` first, then runs
     `pw sessions create --type desktop --name <app>-${PW_RUN_SLUG} --wait <resource>`.
     `pw` authenticates from the job's environment (`permissions: ['*']`).
   - **On a compute node** it adds `--environment <name>` and one `--param key=value`
     per scheduling parameter (`walltime`, `cpusPerTask`, `schedulerDirectives`, and
     whatever else the environment takes, such as `account` or `qos`). The platform
     submits the scheduler job (a *worker*, named after the session) and starts the
     session on its node; `--wait` returns when it runs. The step reaches that node
     with `pw ssh worker/<worker id> <command>`; the worker id and the scheduler job id
     are in the session's record (`scheduling.workerId` and `scheduling.schedulerJobId`
     in `pw sessions ls -o json`).
   - It finds the display the session opened, starts the application on it detached
     (`setsid`, so it outlives the step and the run), and waits for the application's
     own ready line in its log, which sits in the run's directory. A status file the
     detached wrapper writes when the application exits ends the wait at once, so the
     step never polls a process on another node.
   - The step's `cleanup:` runs `cancel.sh`, which does nothing once the ready marker
     exists and otherwise stops the application and the session.

The session's display is not in the session's record, and nothing in the VNC server's
command line or environment names the session. On the login node it is the one `Xvnc`
of the user that was not running before `pw sessions create`; two new ones fail the run.
On a compute node it is the `Xvnc` whose environment carries the worker's scheduler job
id (`SLURM_JOB_ID`, `PBS_JOBID`): the worker is the session's own, and its job's only
command is the agent that starts the VNC server.

## The form

The resource, then a `cluster` group hidden when the resource has no scheduler:
`Submit to the scheduler` with the shared wording, then what the platform's scheduling
takes instead of a SLURM or PBS block: an **Environment** (empty: the one named after the
scheduler's default partition or queue, which the platform detects for each), an
optional walltime (empty: the environment's default, which the platform applied to a
session scheduled without one; an environment has a maximum it enforces), cores, GPUs, scheduler directives, and a key=value editor for the
environment's other parameters. One `general` variant serves every platform, because a
site's scheduler settings live in its environments, not in the YAML.

## What "done" and "clean" mean here

- **Done**: the application's ready line, read by the workflow, not by the test. A
  session that is `running` only proves the VNC server started.
- **Teardown**: `pw sessions stop <name>` (or the Sessions page). An X client exits when
  its X server goes away, and a session scheduled through an environment ends its
  worker and scheduler job with it. The README says so.
- **Cancel or failure before ready**: `cancel.sh` kills the application's whole process
  session on the node it runs on, then stops the session. It must work from nothing
  (a cancel can land in the step's first second) and find the application by its
  command line, never by a pid file (pitfalls, "A step's own `cleanup:`"). A cancel
  while the scheduler job is still queued stops the session, which cancels the job.
- **Test**: `_test.session: true` in the test (`tools/tests/README.md`): pass = the run
  completes and `pw sessions ls` shows `<app>-<run slug>`; teardown = `pw sessions
  stop`, after which the session, its worker, its scheduler job and the application's
  processes must be gone. A cancel test (`_test.cancel_when`) cancels once the
  application has been started and passes when the run's own cleanup left none of
  those. A failure-path test gives a value the controller refuses.

## What it needs from the cluster

- The run's directory and the install directory on a file system the compute nodes
  share, since the step on the login node and the application on the compute node meet
  in files there.
- An X server with what the application needs. Isaac Sim needs GLX; its launcher checks
  the display before starting and fails with a message.
- `pw` on the login node's `PATH` (`~/pw`), as for every workflow that calls it.
