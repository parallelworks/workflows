# Omniverse: Isaac Sim's window in a desktop session

Isaac Sim's own GUI (the stage, the viewport, the physics, every extension) in one of
the platform's [desktop sessions](https://parallelworks.com/docs/run/sessions/desktops),
the kind the Sessions page starts, on a GPU host's login node or on one of its compute
nodes, from the same Singularity image the other workflows run.

```
form ──► checks, the SIF, ──► pw sessions create ──► Isaac Sim on the ──► Sessions: omniverse-<run slug>
         the launcher          on the login node,      session's display    the run completes when Kit
         installed             or scheduled on a                            reports its window ready
                               compute node
```

Preprocessing runs on the login node: the controller checks the form, pulls the SIF once
and installs `app/isaac-sim-gui.sh` beside it. The desktop job then runs
`app/desktop-session.sh`, also on the login node: it starts the desktop session
`omniverse-<run slug>` with `pw sessions create`, starts the launcher on the session's
display (`app/desktop-node.sh`, on the node the session is on), and waits for Kit to
report `app ready`. The launcher is the same script a user can run from any desktop
session's terminal:

```bash
~/pw/software/omniverse/isaac-sim-gui.sh            # PhysX
~/pw/software/omniverse/isaac-sim-gui.sh newton     # Newton physics
~/pw/software/omniverse/isaac-sim-gui.sh physx ~/pw/omniverse/stages/study   # and follow a stage
```

## Form

| Field | Default | Notes |
|---|---|---|
| GPU host | none | the node the session runs on needs an NVIDIA GPU and `singularity` or `apptainer` |
| Submit to the scheduler | off | off: the login node. On: a compute node, through the fields below |
| Environment | the default partition's | the environment of the cluster the session is scheduled through |
| Walltime | the environment's default | the desktop ends with the scheduler job |
| Cores per job | 8 | Kit stalls on the one core a job gets by default |
| GPUs per job | 0 | as a scheduler directive; 0 for cloud clusters, whose GPU nodes define no GRES |
| Scheduler directives | none | `#SBATCH` or `#PBS` lines for the session's job |
| Scheduling parameters | none | other parameters of the environment, `key=value` per line (`account=...`, `qos=...`) |
| SLURM account, QoS | the environment's | `hsp-desktop` and `noaa-desktop`, on-premises SLURM clusters |
| Node type | none | `hsp-desktop`, the DSRC systems that select nodes by constraint; the GPU nodes of the Navy and AFRL ones are `mla` |
| PBS account | the environment's | `hsp-desktop` |
| Application | Isaac Sim (PhysX) | or with Newton physics |
| Stage to follow | none | a stage directory or a `.usd`, `.usda` or `.usdc` file; see below |
| Software | `${HOME}/pw/software` | a SIF of your own, the install directory |

Paths are absolute or start with `~`, your home directory on the cluster.

## On a compute node

The platform schedules a desktop session itself: with **Submit to the scheduler**, the
workflow runs `pw sessions create --environment <name>` with the walltime, the cores,
the directives and the other parameters as `--param` values, the platform submits the
scheduler job (the session's *worker*), and the session starts on the job's node. The
step then reaches that node with `pw ssh worker/<id>` to start Isaac Sim on the
session's display, which is the one VNC server started inside that scheduler job.

An [environment](https://parallelworks.com/docs/compute/environments) is a partition or
queue with its limits and defaults, listed on the cluster's Environments tab and by
`pw environments ls --cluster <cluster>`. Every partition has one of its own name; a
cluster's owner can add others, and `pw environments get --cluster <cluster> <name>`
shows the parameters one takes and requires. What differs between sites is mostly in
their environments, so the `hsp-desktop` (`activate.hpc.mil`) and `noaa-desktop`
(`noaa.parallel.works`) variants only add the account, the QoS and, on `hsp`, the node
type as fields. A field left empty keeps the environment's own value, and a line typed
under Scheduling parameters or Scheduler directives wins over the field. Directives are
one parameter of the environment: a node type, a number of GPUs or a directive given on
the form replaces all the directives saved in the environment.

The install directory, a stage to follow and the run's directory must be on a file
system the compute nodes share, since the step on the login node and Isaac Sim on the
compute node meet in files there. On a cloud cluster the node boots first, which adds a
few minutes before the session starts; while the scheduler holds the job, the run's log
says so once a minute, with the job's state. A node the cloud cannot create keeps the
job waiting until the scheduler gives up on it (`pw cluster view <cluster>` shows why);
canceling the run then removes the session and its job.

## The session

The run's notice gives the session's URL, and the session is listed under Sessions.
Once the node's shader caches exist (the render workflow's runs share them), Isaac
Sim's window is ready about a minute after the session starts; the first start on a
node compiles the shaders, which takes a few minutes. The run fails when Isaac Sim
exits before then, or is not ready after 15 minutes, with the end of its output; all
of it is in `isaac-sim.log` in the run's directory.

The session outlives the run. Stop it from the Sessions page or with
`pw sessions stop omniverse-<run slug>`: Isaac Sim exits with the session's X server,
a scheduled session's scheduler job ends and its node is released, and nothing of the
run is left. A desktop on a compute node holds the node until then or until its
walltime. A run that fails, or is canceled before Isaac Sim is ready, ends Isaac Sim
and stops the session itself (`cancel.sh` in the run's directory, which the job's
cleanup runs), also while the scheduler job is still queued.

Isaac Sim renders on the GPU in its container and draws its window through the
session's X server, which needs the GLX extension. The launcher checks for it before
starting Kit, since NVIDIA's driver crashes without it; desktops started by an older
platform agent lack it. A GPU whose memory other processes hold leaves Isaac Sim
running and never ready: the run fails a minute after the renderer first reports it is
out of GPU memory, and its log lists the GPUs and what holds them. On the login node the session's display is the one VNC server
that appears while `pw sessions create` runs, so when two desktops start there at the
same moment the run fails and asks to be run again.

## Other desktop sessions

The controller also adds an **Isaac Sim** entry (PhysX, an empty stage) to the
Applications menu of the desktop sessions, through
`~/.local/share/applications/pw-isaac-sim.desktop`, and the launcher runs from the
terminal of any desktop session on a GPU node that shares the home directory, whoever
started it.

## Following a stage

Given **Stage to follow**, Isaac Sim opens that stage (`study.usda` when the field is a
directory) once the file exists, frames it, and checks every 3 seconds for layers that
changed on disk. A changed study or design file is reloaded, and the view is framed
again when designs were added. The [usd-export](../usd-export/README.md) workflow
writes such a stage from simulation results, so a desktop started on the same stage
directory shows each design as the export adds it, while the study is still running.

A stage can carry two hints in its layer metadata, and usd-export's `flow.usda` (one
design's flow in 3D, with tracer particles) carries both: `pw:view`, an eye and a target
the camera is placed at instead of framing the stage, and `pw:play`, which starts the
timeline over the stage's time range in a loop. Give `<stage directory>/flow.usda` as
**Stage to follow** to open the animation; the export rewrites it when a better design
arrives, and the open stage switches to that design while it keeps playing.

The stage the app shows is an in-memory layer with the study file as its sublayer.
Changes made in the app, such as a field picked in the Property panel, go to that
layer, so they survive the study's reloads and the study file is never written. Save
them with File > Save As. Opening another stage from the File menu ends the following.
The script is `app/stage-follow.py`, which `isaac-sim-gui.sh` hands to Kit's exec option.

## Tests

`tests/general-desktop/` holds the recorded tests (`tools/tests/README.md`); a desktop
test sets `_test.session`, so its pass is the run completing with the session listed,
and its teardown is `pw sessions stop`.

| Test | What it shows |
|---|---|
| `<resource>` | Isaac Sim ready in a session on the login node |
| `-stage` | the same, following a usd-export stage given as a path under `~` |
| `-no-image` | a SIF that does not exist fails the run before any session |
| `-cancel` | a cancel once Isaac Sim was started leaves no session or process |
| `-compute-no-gpu` | the compute-node route on a node without a GPU: the session scheduled, Isaac Sim started on the node, the failed run leaving no session, worker or job |
| `-compute-no-gpu-cancel` | a cancel once Isaac Sim was started on the compute node |
| `-compute-cancel-queued` | a cancel while the session's scheduler job was still queued |
| `-compute`, `-compute-cancel` | Isaac Sim ready on a GPU compute node, and a cancel there |

The last row has no passing row yet: on the day the others were recorded the cloud had
no capacity for a GPU compute node, and the one run that waited for it was canceled.
What it would add to the rows above is Isaac Sim reaching its window on a compute
node's GPU, with the launcher and image that reach it on the login node's.

