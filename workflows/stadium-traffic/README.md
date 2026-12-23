# Stadium traffic: game days at Arlington Park

Workflows that study what a game at the stadium proposed for the former Arlington Park
racecourse (Arlington Heights, Illinois) does to the roads. One folder, one workflow per
tool: each tool has its own YAML, its own code folder and its own recorded tests.

None of them is an engineering study, and no traffic engineer has certified their results.

| Tool | Workflow | Code | Tests | Read |
|---|---|---|---|---|
| Eclipse SUMO, a simulation of every car over about 170 square miles | `yamls/general-sumo.yaml` | `sumo/` | `tests/general-sumo/` | [docs/sumo.md](docs/sumo.md) |
| The project team's private `traffic-study` tool (Highway Capacity Manual formulas), run case by case | `yamls/general-ratings.yaml` | `ratings/` (the wrapper only; the tool is not in this repository) | `tests/general-ratings/` | [docs/ratings.md](docs/ratings.md) |
| MATSim, an agent-based simulator for whole regions: the shell that runs a scenario as a study of cases, with no regional scenario and no game trips yet | `yamls/general-matsim.yaml` | `matsim/` | `tests/general-matsim/` | [docs/matsim.md](docs/matsim.md) |

## The game day

`common/game-day.json` is the game day: where the site is, the games (weekday and kickoff),
how long a game lasts, the uncertain assumptions with their defaults (attendance, share
arriving by car, people per car, ...) and the arrival and departure schedule of the May 2026
public report. The simulation reads it: a run checks it out beside `sumo/`. It is there for
MATSim's game trips too, which do not exist yet. The ratings read the private study's own
assumptions instead; nothing of that study is copied here.

## Report

`report/` is the technical report on the simulation, of December 2026, with the data and the
scripts it is built from. See [docs/sumo.md](docs/sumo.md#report).
