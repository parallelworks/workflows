# Stadium traffic: what a game at Arlington Park does to the roads

A Monte Carlo traffic study of the stadium proposed for the former Arlington Park
racecourse in Arlington Heights, Illinois, on public data and open-source software. Each
run simulates one day twice, with and without a game, vehicle by vehicle over about 145
square miles from Hoffman Estates to O'Hare. The difference is the game. Many runs
with different assumptions give a range instead of one number.

It is a computing demonstration, not an engineering study, and no traffic engineer has
certified it.

## How the pieces connect

```
general.yaml
 ├─ preprocessing   SUMO and the road model (both once per cluster), the capacity benchmark,
 │                  the capacity screen, then workflows/doe samples the assumptions
 ├─ cases 1..n      matrix of script_submitter jobs, one per case, its simulations side by side
 ├─ results         if: always() - results.csv and the page's files, from what finished
 └─ page            unless canceled: the page as an endpoint, checked by wait_for_endpoint
```

## Running it

Pick the cluster, then **Load saved inputs**:

| Saved inputs | What it runs | Where | Time |
|---|---|---|---|
| `quick_look` (the form's defaults) | 2 cases of a Monday night game on today's roads: does it work, a first look | login node | 21 min |
| `monday_night` | 20 cases of a Monday night game on today's roads: how often it locks up, and where | SLURM, 20 cases at a time | 21 min |
| `full_study` | 48 cases of Monday night and Sunday noon, on today's roads and with the ramps: the busiest-hour limit | SLURM, 20 cases queued | about 75 min |

The times were measured on a cloud cluster with a 16-vCPU login node and up to 10 compute
nodes of 8 cores, with SUMO and the road model already installed (a cluster's first run adds
about 10 minutes) and the nodes started cold (about 4.5 minutes of each SLURM time). A study
lasts about as long as its slowest case, and a game day that locks up takes up to 15 minutes
to simulate on its core.

The full study is bound by its total work, about 70 core-minutes per case, so it is the one
that more nodes speed up: replaying its measured simulation times gives 76 minutes on 10
nodes and 47 on 20. Its measured run took 90 minutes, 20 of them lost when five nodes
restarted mid-run and SLURM ran their cases again; its results matched an earlier run cell
for cell.

### How the cases run in parallel

A **case** is one draw of the uncertain assumptions. For each game it makes four
simulations: the ordinary day and the game day, each before and after the game (six with
the ramps, which add a game day of their own). They do not depend on each other, so they run
side by side, one core each, and a case takes about as long as its slowest one: 8 to 15
minutes on a Monday night, where the game-day arrival is the longest.

- **On the login node** (Submit cases to the scheduler off), *Cases at a time* cases run side
  by side. Keep *Cases at a time* × simulations per case within the node's cores: 2 one-game
  cases fill 8 cores.
- **With SLURM** (Submit cases to the scheduler on), every case is one job asking for
  `--nodes=1 --ntasks=1 --cpus-per-task=<its simulations>`, at most a node's cores. The
  scheduler packs the jobs onto nodes: an 8-core node runs 2 one-game cases at once, or 1
  case of two games with both road networks (12 simulations, the last 4 as cores free up).
  *Cases at a time* is how many jobs are queued at once: at least what the cluster's nodes
  hold (20 one-game cases on 10 nodes); the jobs beyond that wait in the queue and start as
  cores free up.

The preprocessing log says how many cores each case asks for, and warns when the cases set
to run at a time would overload the login node.

| Field | What it does |
|---|---|
| Games to simulate | Monday night, Sunday noon, both, or all four kickoffs; every case runs in each |
| Number of cases | Cases of the sampled assumptions; about 20 for ranges and the table of what moves the results, about 50 for the busiest-hour limit (with 20, most runs lock up and too few hold to place it) |
| Roads | Today's roads, or also with two-lane direct ramps between IL-53 and the lots (an illustration, not a proposal) |
| Uncertain assumptions | `name lowest highest`, one per line; names from `app/config.json` → `parameters`; a misspelled one stops the run in its first step |
| Results page | Serves the page as the endpoint `stadium-traffic-<run slug>` |
| Submit cases to the scheduler | One SLURM (or PBS) job per case; off runs the cases on the login node |
| Cases at a time | Jobs queued at once with the scheduler; cases side by side on the login node |
| Walltime per case | A case takes 8 to 15 minutes on a Monday night with a core per simulation, longer when it has more simulations than a node has cores |
| Software → Install directory | Where SUMO (`venv-<hash>`) and the built road model (`model-<hash>`) are kept and reused; a new version of either adds a directory next to the old one, which can be deleted by hand |

Start small and look at the page before scaling up. `How far to trust it` on the page must
still show the ordinary day close to the counts. A run whose ordinary day jams on its own
(below 20 mph across the area, or thousands of `teleports_base` in `results.csv`: cars stuck
for a minute that the simulator waved through) says nothing about the game; the page leaves
such runs out and says how many.

The page stays up after the run, until `pw endpoints delete stadium-traffic-<run slug>` or
the cluster stops. `study/site/stadium-traffic.html` is the same page in one file that opens
in a browser without a server: keep that one.

## The model

| Step | File | What it does |
|---|---|---|
| Roads | `app/network.py` | OpenStreetMap roads to a SUMO network; corrects lanes; adds the parking gates |
| Everyday traffic | `app/background.py` | Trips weighted until they reproduce the state's counts, hour by hour |
| Signals | `app/signals.py` | Green time per movement, by the Highway Capacity Manual's critical-movement method |
| Benchmark | `app/benchmark.py` | Freeway lane, merge and signal capacity against the manual; more than 10% off stops the run |
| Capacity screen | `app/capacity.py` | Cars wanting each road over its capacity, without simulation; rechecks the May 2026 public report's streets |
| One case | `app/simulate.py`, `app/metrics.py` | The paired days and what they say |
| Study | `app/run_batch.py`, `app/case.sh`, `app/collect.py` | A case's simulations side by side; the table and the page |

**The ordinary day and the game day share every everyday trip**, so their difference is the
game. Drivers pick routes on the traffic of the moment, as navigation apps do. A run is one
evening, not an equilibrium, so there is nothing to converge; the spread comes from the
seeds and the sampled assumptions.

**Where fans come from**: census tracts within 100 miles, thinning with distance, each
entering the study area on the road that gives the shortest trip.

**Gates**: 9 lanes at four driveways the racecourse already has (two on Euclid Avenue, one
each on Wilke and Rohlwing Roads). `app/config.json` holds them, with every other constant.

**"Locks up"** means traffic across the whole area falls below half its ordinary speed for
half an hour. The study's main result is the busiest hour the roads can take before that
happens. Past that point the simulator's minutes are not a forecast: cars waiting for a full
exit block every lane behind them, and nobody turns back or stays home. The page therefore
stops counting at 30 extra minutes.

**"Fails"** means level of service F for two quarter hours in a row: freeways above 45 cars
per mile per lane, streets below 30% of their free speed.

## Data

`app/data/` is a frozen snapshot, so a study can be repeated exactly.

| File | Source | Retrieved |
|---|---|---|
| `area.osm.gz` | OpenStreetMap through Geofabrik (© OpenStreetMap contributors, ODbL) | 2026-12-17 |
| `aadt.geojson.gz` | Illinois DOT average daily traffic, service `ADT_COMP_2020Dissolved`; counts of 2017 to 2025 | 2026-12-17 |
| `hourly.json` | FHWA TMAS 2023 volumes, Illinois urban stations, September to December: share of daily traffic by hour and weekday | 2026-12-17 |
| `population.csv.gz` | US Census 2020 centers of population by tract | 2026-12-17 |
| `report_streets.csv` | Tables 2 and 4 of the public report of May 22, 2026 | 2026-12-17 |

## What it leaves

In the run's job directory on the cluster, under `study/`: `cases/case_<j>/` with the
sampled `params.in` and, per game and road network, a `.json` of measures and an `.npz` of
road speeds; `site/` with the page, `results.csv` and `capacity.csv`; `jobs/` with the case
scripts. A case that dies keeps the runs it finished, and run again by hand
(`app/run_batch.py --case <j>`) makes only the rest.

## Branch

The app is checked out from the `stadium-traffic` branch of this repository. Once it is
merged, change `branch: stadium-traffic` in the first step of preprocessing to `canary`.
