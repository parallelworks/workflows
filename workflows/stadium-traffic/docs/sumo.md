# The simulation (SUMO): what a game at Arlington Park does to the roads

A Monte Carlo traffic study of the stadium proposed for the former Arlington Park
racecourse in Arlington Heights, Illinois, on public data and open-source software. Each
run simulates one day twice, with and without a game, vehicle by vehicle over about 170
square miles from Hoffman Estates to O'Hare. The difference is the game. Many runs
with different assumptions give a range instead of one number. The results page plays the two
days side by side on a map, and Design Explorer shows every game day with its own maps.

It is a computing demonstration, not an engineering study, and no traffic engineer has
certified it.

## How the pieces connect

```
yamls/general-sumo.yaml
 ├─ preprocessing   SUMO and the road model (both once per cluster), the capacity benchmark,
 │                  the capacity screen, workflows/doe samples the assumptions, then
 │                  workflows/design-explorer starts serving the game days
 ├─ cases 1..n      matrix of script_submitter jobs, one per case, its simulations side by side;
 │                  each game day is written with its pictures as soon as it is simulated
 ├─ results         if: always() - results.csv and the page's files, from what finished
 └─ page            unless canceled: the page as an endpoint, checked by wait_for_endpoint;
                    a canceled run also removes Design Explorer
```

## Running it

Pick the cluster, then **Load saved inputs**:

| Saved inputs | What it runs | Cores to run every case at once | Time |
|---|---|---|---|
| `quick_look` (the form's defaults) | 2 cases of a Monday night game on today's roads, on the login node: does it work, a first look | 4 | 13 to 15 min measured with 4 cores a case; about 20 with the default 2 |
| `monday_night` | 20 cases of a Monday night game on today's roads: how often it locks up, and where | 40: 5 nodes of 8 | 27 min |
| `full_study` | 48 cases of Monday night and Sunday noon, on today's roads and with the ramps: the limit of cars per game | 384: 48 nodes of 8 | about 20 min; 30 on 40 nodes (from the case times below) |

**How long a study takes.** A case takes about as long as its slowest simulation. With
enough cores to run every case at once, the study takes about as long as its slowest case,
plus about 6 minutes: a minute of setup, 4.5 minutes for cold nodes to start, half a minute
for the results. A cluster's first run adds about 4 minutes: SUMO and its Python install in
seconds, and the model takes about 3.5 minutes to build. With fewer cores,
the cases queue and the study takes about the sum of its case times divided by the cases the
cluster runs at once, plus the same 6 minutes.

| Games and roads | Simulations | Cores per case | A case takes (middle, slowest) |
|---|---|---|---|
| Monday night, today's roads | 4 | 2 | 11, 23 min |
| Monday night, both road networks, a full stadium | 6 | 6 | 14, 16 min |
| Monday night and Sunday noon, today's roads | 8 | 8, a whole node | 11, 11 min |
| Monday night and Sunday noon, both road networks | 12 | 8 | 10, 13 min |
| Four kickoffs, today's roads | 16 | 8 | 13, 14 min |
| Four kickoffs, both road networks | 24 | 8 | 21, 35 min |

These are the case times of seven studies and a 20-case test on nodes of 8 cores, 21 December
2026: 2,456 simulations in 160 cases took 70 minutes on 40 nodes. A case is slow when its
game-day traffic locks up early and badly, so the cases a study draws set its time.

### How the cases run in parallel

A **case** is one draw of the uncertain assumptions. For each game it makes four
simulations: the ordinary day and the game day, each before and after the game (six with
the ramps, which add a game day of their own). They do not depend on each other, and
**Cores per case** (default 2) sets how many run at a time. The longest is the game-day
arrival: with 2 cores it has one to itself, and the other three finish one after another on
the second in about the same time. So 2 cores run one game on today's roads at full speed; 1
takes twice as long, and more is no faster. Each game needs 2 cores, or 3 with the ramps:
Monday and Sunday with the ramps need 6. With fewer, the run warns and each case takes
longer.

- **With SLURM** (Submit cases to the scheduler on), every case is submitted at once, one job
  each asking for `--nodes=1 --ntasks=1 --cpus-per-task=<Cores per case>`. The scheduler
  packs them onto nodes: an 8-core node runs 4 cases of 2 cores. Cases the cluster has no
  room for wait in the queue and start as cores free up.
- **On the login node** (Submit cases to the scheduler off), *Cases at a time* (default 4)
  cases run side by side. Keep *Cases at a time* × *Cores per case* within the node's cores:
  4 cases of 2 cores fill 8.

The preprocessing log says how many cores all the cases need at once, and warns when a case
gets fewer cores than it needs or the login node would be overloaded.

| Field | What it does |
|---|---|
| Games to simulate | Monday night, Sunday noon, both, all four kickoffs, or Central against Eastern kickoff times (the May 2026 public report gives the Eastern ones, an hour late for Illinois); every case runs in each |
| Number of cases | Cases of the sampled assumptions; about 20 for ranges and the table of what moves the results, about 50 for the limit of cars per game (with 20, most runs lock up and too few hold to place it) |
| Roads | Today's roads, or also with two-lane direct ramps between IL-53 and the lots (an illustration, not a proposal) |
| Uncertain assumptions | `name lowest highest`, one per line; names from `common/game-day.json` → `parameters`; a misspelled one stops the run in its first step |
| Results page | Serves the page as the endpoint `stadium-traffic-<run slug>` |
| Serve Design Explorer | Serves every game day, with its animated maps, as the endpoint `design-explorer-<run slug>`; it fills in while the cases run |
| Submit cases to the scheduler | Every case submitted at once, one SLURM (or PBS) job each; off runs the cases on the login node |
| Cores per case | 2 by default, enough for one game on today's roads; each game needs 2, or 3 with the ramps |
| Cases at a time | Login node only: how many cases run side by side (default 4) |
| Walltime per case | A case takes 9 to 23 minutes with a Monday night game, up to 35 with four kickoffs on both road networks; the 1-hour default leaves room |
| Software → Install directory | Where SUMO (`venv-<hash>`) and the built road model (`model-<hash>`) are kept and reused; a new version of either adds a directory next to the old one, which can be deleted by hand |

Start small and look at the page before scaling up. `How far to trust it` on the page must
still show the ordinary day close to the counts. A run whose ordinary day jams on its own
(below 20 mph across the area, or thousands of `teleports_base` in `results.csv`: cars stuck
for a minute that the simulator waved through) says nothing about the game; the page leaves
such runs out and says how many.

The page stays up after the run, until `pw endpoints delete stadium-traffic-<run slug>` or
the cluster stops. `study/site/stadium-traffic.html` is the same page in one file that opens
in a browser without a server: keep that one. Design Explorer stays up the same way, until
`pw endpoints delete design-explorer-<run slug>`. Its study is `study/site/explorer`: copied
anywhere, `python3 workflows/design-explorer/app/design-explorer-server.py --port 8000
--cases-dir <copy>` serves it again, on a laptop too.

## The model

| Step | File | What it does |
|---|---|---|
| Roads | `sumo/network.py` | OpenStreetMap roads to a SUMO network; corrects lanes; adds the parking gates |
| Everyday traffic | `sumo/background.py` | Trips weighted until they reproduce the state's counts on roads and on the ramps within 5 miles, hour by hour; trucks count as 2 cars; the tollways take the Tollway's split by direction in the peak hours |
| Signals | `sumo/signals.py` | Green time per movement, by the Highway Capacity Manual's critical-movement method |
| Benchmark | `sumo/benchmark.py` | Freeway lane, merge and signal capacity against the manual; more than 10% off stops the run |
| Capacity screen | `sumo/capacity.py` | Cars wanting each road over its capacity, without simulation; rechecks the May 2026 public report's streets |
| One case | `sumo/simulate.py`, `sumo/metrics.py` | The paired days and what they say |
| Pictures | `sumo/render.py` | Per game day: an animation of the area's road speeds without and with the game, and two stills |
| Study | `sumo/run_batch.py`, `sumo/case.sh`, `sumo/collect.py` | A case's simulations on its cores; the table, the page and the Design Explorer study |

**The ordinary day and the game day share every everyday trip**, so their difference is the
game. Drivers pick routes on the traffic of the moment, as navigation apps do. A run is one
evening, not an equilibrium, so there is nothing to converge; the spread comes from the
seeds and the sampled assumptions.

**Where fans come from**: census tracts within 100 miles, thinning with distance, each
entering the study area on the road that gives the shortest trip.

**Where the cars go**: most park on the site, through 9 gate lanes at four driveways the
racecourse already has (two on Euclid Avenue, one each on Wilke and Rohlwing Roads). A share
parks on streets 0.4 to 1.2 miles from the stadium, and a share drops off at a gate and drives
away, back again after the game. `parking_spaces` caps the cars the site takes; the rest park
off it. `common/game-day.json` holds the game day (where the site is, the games, the uncertain
assumptions and their defaults, the public report's schedule), apart from this model so that
another tool of this folder can read the same one (today only this one does);
`sumo/config.json` holds every constant of this model.

**"Locks up"** means traffic across the whole area falls below half its ordinary speed for
half an hour. The study's main result is the number of cars a game can bring before that
happens. Past that point the simulator's minutes are not a forecast: cars waiting for a full
exit block every lane behind them, and nobody turns back or stays home. The page therefore
stops counting at 30 extra minutes.

**"Fails"** means level of service F for two quarter hours in a row: freeways above 45 cars
per mile per lane, streets below 30% of their free speed.

## Data

`sumo/data/` is a frozen snapshot, so a study can be repeated exactly.

| File | Source | Retrieved |
|---|---|---|
| `area.osm.gz` | OpenStreetMap through Geofabrik (© OpenStreetMap contributors, ODbL) | 2026-12-17 |
| `aadt.geojson.gz` | Illinois DOT average daily traffic, service `ADT_COMP_2020Dissolved`; counts of 2017 to 2025 | 2026-12-17 |
| `hourly.json` | FHWA TMAS 2023 volumes, Illinois urban stations, September to December: share of daily traffic by hour and weekday | 2026-12-17 |
| `population.csv.gz` | US Census 2020 centers of population by tract | 2026-12-17 |
| `report_streets.csv` | Tables 2 and 4 of the public report of May 22, 2026 | 2026-12-17 |
| `tollway_peak.csv` | Illinois Tollway, [Traffic Data Report 2024](https://illinoisvirtualtollway.com/downloads/traffic/2024Traffic_Data_Report.pdf), pages B-3 and B-7: cars each way in the morning and evening peak hours on I-90 and I-294 | 2026-12-21 |

`aadt.geojson.gz` also carries the state's counts on ramps and of trucks. `sumo/config.json` →
`checks` holds the Tollway's measured 2024 evening speeds (the same report, its roadway
performance figures), which every study's ordinary day is compared with.

## What it leaves

In the run's job directory on the cluster, under `study/`: `cases/case_<j>/` with the
sampled `params.in` and, per game and road network, a `.json` of measures and an `.npz` of
road speeds; `site/` with the page, `results.csv` and `capacity.csv`; `site/explorer/` with
one Design Explorer case per game day (`case_<1000 x game and network + case>`: `params.in`,
`results.out`, `images/traffic.gif`, `before.png`, `after.png`); `jobs/` with the case
scripts. `site/study.json` records, under `code`, a link to the commit of this directory the
run used, read when the run started from the branch the YAML checks out; the page links to it too. A case that dies
keeps the runs it finished, and run again by hand (`sumo/run_batch.py --case <j>`) makes only the
rest.

## Tests

In `tests/general-sumo/`, with one CSV row per launch (the commit, the result, what was left).

| Test | What it checks |
|---|---|
| `unknown-assumption` | A misspelled assumption stops the run in its first step, before a study folder is made |
| `poc` | 2 cases on the login node: the results, the page, the animated maps and both endpoints |
| `login-cancel` | A run canceled while SUMO runs on the login node leaves no process and no endpoint, and each case wrote how it ended |
| `slurm` | 20 cases, each a scheduler job on a compute node, all running at the same time; the commit of the code is recorded |
| `slurm-cancel` | A run canceled while its jobs run leaves no scheduler job, and no process or endpoint on the login node |
| `install` | From an install directory that is not there: SUMO and its Python are installed, the model is built, and 2 cases run from them |

All six passed on 23 December 2026, on a cloud SLURM cluster of x86_64 nodes: `poc`, `slurm`
and `slurm-cancel` at commit `bae45da`, the other three at `b5e384f`. Between the two commits
only the two install scripts changed here (their lock, and the Python they bring), which
`install` covers. `slurm`'s check that all cases run at the same time replaced, after its
recorded launch, one that timed how fast the nodes started; it holds on that launch's files.
`login-cancel` has a failed row before its pass: the test canceled during setup, where a
short SUMO run times the node, before any case had started.

The tests look for left processes on the login node only: a compute node's processes end
with their scheduler job, and nothing here looks at the node itself. PBS and ARM nodes have
never been run.

## Report

`../report/` is the technical report of December 2026, in its second edition, on seven runs of
this workflow, in Markdown and PDF, with the files of those runs it was built from
(`../report/data/`) and the scripts that build it (`../report/analysis/`): `build.py` fills every
number of `report.template.md` from the data and draws the figures. Its links to the code
point at the commit the runs used, `e42bc68`, where this code was still in `app/` and the workflow
in `yamls/general.yaml`. Its section 2 says what changed in the model
since the first edition, and why.
