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
 ├─ workers 1..n    matrix of script_submitter jobs, each running its share of the cases
 ├─ results         if: always() - results.csv and the page's files, from what finished
 └─ page            unless canceled: the page as an endpoint, checked by wait_for_endpoint
```

## Running it

Pick the cluster, the games and the number of cases. The defaults are a proof of concept:
2 cases of a Monday night game on the login node. **Load saved inputs → `full_study`** runs
48 cases of two games on two road networks as 10 SLURM jobs of one node each (about 1.5 hours
on 16-core nodes).

| Field | What it does |
|---|---|
| Games to simulate | Monday night, Sunday noon, both, or all four kickoffs; every case runs in each |
| Number of cases | Cases of the sampled assumptions; about 20 for ranges, 12 at least for the table of what moves the results |
| Roads | Today's roads, or also with two-lane direct ramps between IL-53 and the lots (an illustration, not a proposal) |
| Uncertain assumptions | `name lowest highest`, one per line; names from `app/config.json` → `parameters`; a misspelled one stops the run in its first step |
| Workers → Jobs | Jobs the cases are shared among, one whole node each; 1 on the login node |
| Workers → Simulations at a time | Per job; empty means one per physical core, each needing up to 3 GB |
| Results page | Serves the page as the endpoint `stadium-traffic-<run slug>` |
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
| Study | `app/run_batch.py`, `app/collect.py` | A worker's share of the cases; the table and the page |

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
road speeds; `site/` with the page, `results.csv` and `capacity.csv`; `workers/` with the
job scripts. A worker that dies keeps its finished cases.

## Not on GitHub yet

Until the first merge the app is read from `~/pw/dev/stadium-traffic` in the launching
user's workspace (the second step of preprocessing). After the merge, delete that step and
uncomment the checkout above it.
