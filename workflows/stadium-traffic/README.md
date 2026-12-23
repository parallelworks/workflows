# Stadium traffic: game days at Arlington Park

Workflows that study what a game at the stadium proposed for the former Arlington Park
racecourse (Arlington Heights, Illinois) does to the roads. One folder, one workflow per
tool: each tool has its own YAML, its own code folder and its own recorded tests, and they
share the game-day assumptions.

None of them is an engineering study, and no traffic engineer has certified their results.

| Tool | Workflow | Code | Tests | Read |
|---|---|---|---|---|
| Eclipse SUMO, a simulation of every car over about 170 square miles | `yamls/general-sumo.yaml` | `sumo/` | `tests/general-sumo/` | [docs/sumo.md](docs/sumo.md) |

## What the tools share

`common/game-day.json` is the game day: where the site is, the games (weekday and kickoff),
how long a game lasts, the uncertain assumptions with their defaults (attendance, share
arriving by car, people per car, ...) and the arrival and departure schedule of the May 2026
public report. A run checks it out beside the tool's own folder.

## Report

`report/` is the technical report on the simulation, of December 2026, with the data and the
scripts it is built from. See [docs/sumo.md](docs/sumo.md#report).
