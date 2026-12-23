# The regional scale (MATSim): a scenario run as a study of cases

`yamls/general-matsim.yaml` runs a [MATSim](https://matsim.org) scenario as cases, each a
job of its own, and leaves volumes and travel times per road and hour. MATSim is an
open-source, agent-based simulator made for whole regions: every traveler has a day plan,
and the simulation repeats the day until the plans settle.

**This is the shell only.** It installs MATSim, runs the scenario it is given and collects
the roads' results. The scenario must be one that MATSim's own launcher
(`org.matsim.run.RunMatsim`) runs from its config file alone: one that needs a run class or
modules of its own is not run by this workflow. It holds no model of the Chicago region and no game trips:
those need a regional scenario (a network and a population with plans) that this repository
does not have. Until then its tests run on `equil`, the small sample scenario that comes
with MATSim.

## Running it

Pick the cluster, then **Load saved inputs**: `quick_look` runs the `equil` sample as 2
cases on the login node, in about a minute.

| Field | What it does |
|---|---|
| Scenario folder | A folder on the cluster with a MATSim config file and the files it names. Empty runs the `equil` sample |
| Config file | The config's name inside that folder (default `config.xml`) |
| Iterations | The last iteration to run; empty keeps the config's own |
| Number of cases | Each case runs the scenario once with its own random seed |
| Random seed | Case 1 takes it, case 2 the next one, and so on |
| Submit cases to the scheduler | Every case submitted at once, one SLURM or PBS job each. Otherwise on the login node, *Cases at a time* |
| Cores per case | MATSim's threads for a case |
| Memory per case | Java's heap, in GB. A regional scenario needs far more than the sample's default of 4. The job itself asks the scheduler for no memory: where the scheduler enforces it, ask in *Scheduler directives* |
| Walltime per case | One hour by default |
| Software → Install directory | Where Java and MATSim are kept and reused |

A case is the same scenario with another random seed: the spread between cases is the part
of a result that is chance. Other differences between cases (a game, its size) are not in
the form yet.

## What it installs

`matsim/install.sh` puts two pinned downloads in `~/pw/software/matsim/2026.0`, once per
cluster, and checks each against its SHA-256 before unpacking:

| What | Version | From |
|---|---|---|
| MATSim | 2026.0 (10 April 2026) | the release zip of `matsim-org/matsim-libs` on GitHub |
| Java runtime | Eclipse Temurin 25.0.5.1+2, the version MATSim 2026.0 is built for | `adoptium/temurin25-binaries` on GitHub, for x86_64 or aarch64 |

About 320 MB. A later run finds the install complete and downloads nothing. No container
is used. The cluster's own Java, when it has one, is not used either. The runtime is the one
for the login node's kind of processor, so the compute nodes must be of the same kind; the
aarch64 download has never been run.

## How a case runs

MATSim's launcher takes a config file and nothing else, and reads the files a config names
from the folder the config is in. `matsim/case_config.py` therefore gives each case a folder
of its own, `study/cases/case_<n>/scenario/`, with a link to every entry of the scenario
folder and, beside them, `case-config.xml`: the scenario's config with the case's output
folder, random seed, threads and, when the form gives one, last iteration. The scenario
folder is only read. Files a config names must be inside the scenario folder or be absolute
paths; `../` out of the folder would not resolve.

The case's config also asks MATSim for gzip output in place of its default, zstd, so that
`matsim/roads.py` reads the events with Python's standard library.

## What a run leaves

In the run's job directory on the cluster, `~/pw/jobs/<run>/study/`:

| Path | Contents |
|---|---|
| `results/roads.csv` | Every case's roads, one row per case, link and hour that saw a vehicle: the link's nodes, length, lanes and capacity (vehicles an hour), the vehicles that left it in that hour, their mean travel time on it and its free-flow time, in seconds |
| `results/cases.csv` | One line per case: seed, threads, node, MATSim's seconds, links used, vehicles, vehicle-hours |
| `cases/case_<n>/output/` | MATSim's own output of the case, complete |
| `cases/case_<n>/matsim.log` | MATSim's log |
| `cases/case_<n>/roads.csv`, `case.json` | The case's own roads table and summary |
| `jobs/` | The case scripts and their exit files |

A vehicle counts on a link in the hour it leaves it. Its travel time on the link is counted
when it also entered the link from another one, so the first link of a trip adds to the
volume and not to the travel time. The numbers are those of the last iteration.

The run registers no endpoint and leaves nothing running. A case that fails or is killed
fails the run; the tables then hold the cases that finished. A canceled run removes its
scheduler jobs and its MATSim processes.

## Tests

In `tests/general-matsim/`, with one CSV row per launch (the commit, the result, what was
left), on the `equil` sample:

| Test | What it checks |
|---|---|
| `login-sample` | The saved inputs: 2 cases on the login node, each with its roads table, from the pinned Java and MATSim |
| `own-scenario` | A scenario folder given in the form, with spaces in the folder's and the config's names: 2 cases run from it with the form's iterations, and no file of the folder is changed, added or removed |
| `slurm-sample` | 2 cases, each a scheduler job on a compute node, with the form's iterations and their own seeds |
| `login-cancel` | A run canceled while MATSim iterates on the login node leaves no process, and each case wrote how it ended |
| `slurm-cancel` | The same cancel with the cases as scheduler jobs: no job is left |
| `missing-scenario` | A scenario folder that is not there stops the run before any case is written |
| `install` | From an install directory that is not there: the run downloads and checks the pinned Java and MATSim, and its cases run from that install |

All seven passed on 23 December 2026 at commit `b5e384f`, on a cloud SLURM cluster of x86_64
nodes. `install` has a failed row from an earlier commit: the test's own check was wrong,
the install had worked.

The cancel tests look for left processes on the login node only: a compute node's processes
end with their scheduler job, and nothing here looks at the node itself. Never run: a
scenario larger than the sample, PBS, an ARM node.

## Files

| Path | Role |
|---|---|
| `yamls/general-matsim.yaml` | The form and the jobs |
| `matsim/install.sh` | The pinned Java and MATSim, with their checksums |
| `matsim/case_config.py` | A case's folder and config |
| `matsim/case.sh` | The job one case runs as |
| `matsim/roads.py` | Volumes and travel times per road and hour, from MATSim's events |
| `matsim/collect.py` | The study's tables |
