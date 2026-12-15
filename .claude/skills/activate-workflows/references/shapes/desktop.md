# Shape: a desktop session

The jobs after preprocessing for a workflow that opens a GUI application in one of the
platform's [desktop sessions](https://parallelworks.com/docs/run/sessions/desktops),
the kind the Sessions page starts. The run ends when the application reports ready; the
session outlives the run until `pw sessions stop <name>`. No KasmVNC container and no
`script_submitter`: the platform starts the desktop, on the login node or on a compute
node it schedules itself (AGENTS.md, "Desktops"). Copy the one worked example,
`workflows/omniverse/yamls/general-desktop.yaml` with `app/desktop-session.sh` and
`app/desktop-node.sh`. The platform facts are
[../activate-platform.md](../activate-platform.md) §12.

Recorded on SLURM (December 2026): the login node, and the compute-node route up to the
application's start. PBS has not been run.

## The jobs

1. **preprocessing** on the login node, as everywhere. The controller checks the whole
   form and installs the application's launcher, so everything that can be refused is
   refused before a session or a scheduler job exists.
2. **desktop**, one step on the login node with a step `cleanup:`:
   - It writes `cancel.sh` first, then runs
     `pw sessions create --type desktop --name <app>-${PW_RUN_SLUG} --wait <resource>`.
   - **On a compute node** it adds `--environment <name>` and a `--param key=value` per
     scheduling parameter. The platform submits the scheduler job (the session's
     *worker*) and starts the session on its node; the step reaches that node with
     `pw ssh worker/<worker id> <command>`, the id taken from the session's record.
   - It finds the session's display, starts the application on it detached (`setsid`,
     so it outlives the run), and waits for the application's own ready line in its
     log. A status file the detached wrapper writes when the application exits ends
     the wait at once.
   - The step's `cleanup:` runs `cancel.sh`, which does nothing once the ready marker
     exists and otherwise stops the application and the session.

**Finding the display.** Nothing names it: not the session's record, not the VNC
server's command line. On the login node it is the one `Xvnc` of the user that was not
running before `pw sessions create`; two new ones fail the run. On a compute node it is
the `Xvnc` whose environment carries the worker's scheduler job id (`SLURM_JOB_ID`,
`PBS_JOBID`).

## The form

The resource, then a `cluster` group hidden when the resource has no scheduler:
`Submit to the scheduler` with the shared wording, then what the platform's scheduling
takes in place of a SLURM or PBS block: an **Environment** (empty: the one named after
the default partition or queue), an optional walltime (empty: the environment's
default), cores, GPUs, scheduler directives, and a `key=value` editor for the
environment's other parameters. A site's scheduler settings live in its environments, so
the `hsp` and `noaa` variants only add fields for what a user picks per run: the account,
the QoS and (`hsp`) the node type. **Create Inputs** writes them into the parameters and
directives files ahead of the editors' lines, and the scripts are the same.

## What "done" and "clean" mean here

- **Done**: the application's ready line, read by the workflow, not by the test. A
  session that is `running` only proves the VNC server started.
- **Teardown**: `pw sessions stop <name>` (or the Sessions page). An X client exits with
  its X server, and a scheduled session ends its worker and scheduler job with it. The
  README says so.
- **Cancel or failure before ready**: `cancel.sh` kills the application's process
  session on its node, then stops the session, which also cancels a job still queued.
  It must work from nothing (a cancel can land in the step's first second) and find the
  application by its command line, never by a pid file (pitfalls, "A step's own
  `cleanup:`").
- **Test**: `_test.session: true` (`tools/tests/README.md`): pass = the run completes
  and `pw sessions ls` shows `<app>-<run slug>`; after `pw sessions stop`, the session,
  its worker, its scheduler job and the application's processes must be gone. A cancel
  test (`_test.cancel_when`) cancels once the application has started; a failure-path
  test gives a value the controller refuses.

## What it needs from the cluster

- The run's directory and the install directory on a file system the compute nodes
  share: the step on the login node and the application on the compute node meet in
  files there.
- An X server with what the application needs. Isaac Sim needs GLX, and its launcher
  checks for it first.
