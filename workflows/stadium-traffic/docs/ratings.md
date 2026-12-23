# The ratings (the traffic-study tool): which intersections and ramps fail

`yamls/general-ratings.yaml` rates the intersections and the freeway ramps around the stadium
proposed at Arlington Park, hour by hour, with the project team's `traffic-study` tool (Highway
Capacity Manual formulas). The tool solves a study in one process. This workflow runs the
same study as separate cases, each a job of its own, and then lets the tool's own code write
its tables and its Word report from them.

**The tool is private.** The tool, its studies and what they produce belong to the project
team. This repository holds only the wrapper in `ratings/`: no code, data or result of the
tool, and not the address of its repository. The wrapper does name what it must to call the
tool: its modules and functions, its tables and columns, the folders and files of its
studies, their scenarios. A run reads the tool from a folder on the cluster and, when the
folder is missing, clones it there with a token of the person who launches the run. Keep a
run's results out of any public place.

No engineer has checked or sealed its results, and they are not the output of the programs
agencies ask for in a filed study.

## How the tool gets onto the cluster

The form's *Traffic-Study directory* (default `~/pw/software/Traffic-Study`) is where the tool
is. A folder that is there is used as it is and only read: nothing is fetched and no token is
used. When it is missing, the `fetch_tool` job clones it:

- **Partial and sparse.** Of the repository's files, only the tool (`trafficstudy/`,
  `pyproject.toml`, `uv.lock`, `README.md`) and, for each study in `ratings/config.json`, its
  `study.yaml` and `inputs/` are downloaded. The contents of every other file stay on the
  server. Their names and the repository's history do come, as with any clone, in the
  clone's git folder. The folder is made readable by its owner only.
- **Pinned.** *Branch or commit of the tool* says what is checked out. The recorded tests
  name a commit.
- **Where from.** *Tool repository*, or when that is empty the account variable
  `RATINGS_TOOL_REPO` (`pw variables -k RATINGS_TOOL_REPO`, which asks for the value): an
  `https://` address with no user name and no token in it. Saved as a secret variable, the
  address is masked in the run's log.
- **The token** is the secret account variable `RATINGS_TOOL_TOKEN`
  (`pw variables -k RATINGS_TOOL_TOKEN`, which asks for the value without showing it). Make
  it as narrow as its issuer allows: reading that one repository, and short-lived. A token
  that reaches every repository of its owner is a risk this workflow cannot remove. Once
  the tool is on a cluster the token is not needed again there: delete it.
- **Which code gets the token.** A run executes `ratings/fetch-tool.sh` from the branch its
  YAML checks out. Save the token only while that branch is one whose changes you trust.

Without a token and without the tool, the run stops in `fetch_tool` with a message that names
the variable. The tool can also be copied to the folder by hand.

### Where the token goes

- Only the one step of `fetch_tool` is handed the token, and that job is skipped when the
  tool is already on the cluster. A step that does not ask for the variable does not get it.
- The platform hands a step its environment by writing it at the top of the step's script
  file in the run's directory, readable by the owner only, and removes that file when the
  step ends, whether it completed, failed or was canceled. The step's first command removes
  the file at once. So the token is in a file on the cluster for a moment: a node lost in
  that moment would leave it there. Seen on a cloud SLURM cluster on 23 December 2026, with
  a made-up value; the platform's record of the run kept the expression, not the value,
  and its log masked the value.
- `ratings/fetch-tool.sh` gives it to git through a helper that reads the environment of the
  one git command it is for and answers only the host of the repository's address. The
  token is in no argument of any program, no git setting, not in the remote's address and
  in no message the script prints. Those git commands start from none of the node's `GIT_`
  variables, read neither the node's nor the user's git settings (which needs git 2.32 or
  later: the script stops on an older one) and run no hook, so no helper stores it and
  nothing else runs beside it. A node that reaches the internet only through a proxy set in
  its git settings cannot clone this way. The script never runs under `set -x`.
- The token is in the environment of that step's processes while they run, which the same
  user and the node's administrator can read.
- The `clone` test checks, after a run that cloned the tool, that no string shaped like a
  GitHub token is in the run's directory or anywhere in the clone, and that the clone's git
  settings hold no credential. It would not find a token of another shape or an encoded one.

## Running it

Pick the cluster, then **Load saved inputs**: `quick_look` (today's roads with no game, on
the login node) or `one_mile` (the whole 1 mile study, every case at once on the scheduler).
A game-day case is long, because its 15-minute intervals are a chain no core can share; the
cases without a game are quick.

| Field | What it does |
|---|---|
| Study area | Which study to run: 1 mile around the site, 3 miles around it, or the region |
| Scenarios | All of them, or a smaller set; the ones without a game are the quick ones |
| Demand cases | The public report's three cases of how many fans drive, or one of them |
| Sensitivity file | Runs the study with one of its sensitivity files in place, on a copy |
| Run game days in 15-minute intervals | On by default. Off rates the hours only, which is far quicker and leaves out the queue tables |
| Serve the results page, Serve Design Explorer | Two endpoints that outlive the run |
| Submit cases to the scheduler | All cases at once, each a SLURM or PBS job. Otherwise on the login node, *Cases at a time* |
| Cores per case | 2 is enough: one for a game day's 15-minute intervals, one for its hours |
| Walltime per case | Two days by default. A case it stops fails the run; see "A case that stops" |
| Traffic-Study directory, Branch or commit of the tool, Tool repository | See "How the tool gets onto the cluster" |

The first run on a cluster installs the tool's Python packages (several hundred MB, pinned
by the tool's `uv.lock`) in `~/pw/software/stadium-ratings`, once for each version of the tool.

## What a case is, and why the numbers are the tool's own

A case is one scenario with one demand case. A case solves its scenario's hours and, on a
game day, the game again in 15-minute intervals, each starting from the queues the one before
left.

`ratings/ratings.py` changes no file of the tool. At run time it replaces the tool's `solve`
with a version that writes each solved hour to disk. When every case has finished, the tool's
own `run` is called with `solve` answering from those files, so the tables, the checks and
`report.docx` are written by the tool's code. This works because an hour's result does not
depend on which hours were solved before it.

Two more things are set from outside the tool:

- A run of part of a study (fewer scenarios or demand cases, or no 15-minute intervals) also
  replaces the tool's `load`, so that the tool sees a study with only that part. A scenario
  whose comparison scenario is left out is then compared with nothing.
- `PYTHONHASHSEED` is fixed at 0, so that the same study gives the same digits in every
  process. A stored 15-minute interval is found again by its clock time, and the queues
  carried into it are compared to a millionth of a vehicle.

### Checking it against the tool in one piece

`ratings.py whole` runs the tool's own `run`, unchanged, on the same copy of a study, and
`ratings/compare.py <split run> <one-piece run>` compares every CSV table of the two, cell by
cell. Compare two runs made on the same kind of computer: last digits can differ between
processors and math libraries.

### A case that stops

A case keeps every hour it has solved in `solves/`. When the scheduler starts it again after
a lost node, it goes on from them. A case stopped by its walltime, or killed, is not started
again: the run fails, and the page shows the cases that finished. To finish such a run by
hand, on the cluster:

```sh
cd ~/pw/jobs/<run>
sbatch --cpus-per-task=2 --time=2-00:00:00 --wrap "bash study/jobs/case_<n>.sh"   # or, on the login node: bash study/jobs/case_<n>.sh
source inputs.sh; source env.sh                                                    # once the case has finished
python workflows/stadium-traffic/ratings/ratings.py merge --work study
python workflows/stadium-traffic/ratings/page.py --work study --site study/site
```

The stored hours are kept apart by the version of the tool and by every input file, so they
are never reused for another study or another version.

## What a run leaves

In the run's job directory on the cluster, `~/pw/jobs/<run>/study/`:

| Path | Contents |
|---|---|
| `site/` | The results page; `site/stadium-ratings.html` is the same page in one file |
| `site/tables/` | The tool's own files, unchanged: its report, its CSV tables and `run.json` with the fingerprint of every input |
| `study/runs/<time>/` | The same files where the tool wrote them, with its figures |
| `explorer/case_<n>/` | Each case for Design Explorer: its numbers, a map of its grades, its queues |
| `cases/case_<n>.json` | Each case's summary and how long each hour took |
| `solves/<tool>-<inputs>/` | Every solved hour |
| `study/study.yaml`, `study/inputs/` | The copy of the study this run used |

Two endpoints outlive the run: `stadium-ratings-<run>` (the page) and `design-explorer-<run>`.
Remove them with `pw endpoints delete <name>`; they also stop with the cluster. A canceled
run removes its scheduler jobs and Design Explorer and starts no page. In Design Explorer the
scenario and the demand case are numbers, in the study file's order.

`scripts/fetch-ratings.sh pw://<user>/<cluster> <run> <folder>` copies a run's page, tables
and case summaries to this computer: the endpoints stop with the cluster, the files do not.

## Tests

The tests are in `tests/general-ratings/`. The rows the runner writes for them, and the
logs it keeps of failed launches, are not in this repository (`.gitignore` there): a row
carries how long a run of the tool took, and a failure log can carry lines of its output.

| Test | What it proves |
|---|---|
| `login-today` | The scenarios without a game for one demand case, on the login node; the tool writes its tables and report; the page and Design Explorer serve; a tool that is on the cluster is not touched and the job that takes the token is skipped |
| `slurm-today` | The same cases, each a scheduler job on a compute node |
| `login-game-hours` | A Sunday game without the 15-minute intervals, on the login node |
| `slurm-cancel` | A run canceled while a game day's intervals are being solved leaves no job, process or endpoint |
| `clone` | From a folder that is not there: the tool is cloned at the pinned commit, only the tool and its studies in a folder of the owner's alone; no string shaped like a GitHub token is in the run's directory or the clone, the repository's address is in no file of the run's directory, and the cases run from the clone |
| `install` | From an install directory that is not there, with the tool on the cluster: the run builds the tool's Python environment in a folder of the owner's alone, and its cases run in it |
| `missing-token` | No tool and no token: the run stops in `fetch_tool` with a message that names the variable, and fetches nothing |

`missing-token` has not been run yet: it needs an account that has no `RATINGS_TOOL_TOKEN`.
No test here runs a game day to the end of its 15-minute intervals: that is a long run.

## Files

| Path | Role |
|---|---|
| `yamls/general-ratings.yaml` | The form and the jobs |
| `ratings/fetch-tool.sh` | The partial, sparse clone of the tool |
| `ratings/install.sh` | The tool's Python environment, built from a copy of the tool |
| `ratings/ratings.py` | `setup`, `case`, `merge`, and `whole` (the tool in one piece, for comparison) |
| `ratings/summary.py`, `ratings/pictures.py` | Each case's numbers and pictures for Design Explorer |
| `ratings/page.py`, `ratings/web/` | The results page, in the platform's look |
| `ratings/case.sh` | The job one case runs as |
| `ratings/config.json` | The three studies' folders, the sensitivity files, the sets of scenarios and demand cases |
| `ratings/compare.py` | Two runs' tables, cell by cell |
| `scripts/fetch-ratings.sh` | Copies a run's files from the cluster |
