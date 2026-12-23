# Stadium traffic: game days at Arlington Park

Workflows that study what a game at the stadium proposed for the former Arlington Park
racecourse (Arlington Heights, Illinois) does to the roads. One folder, one workflow per
tool: each tool has its own YAML, its own code folder, its own tests and its own page under
`docs/`.

None of them is an engineering study, and no traffic engineer has certified their results.
Agencies require Synchro and HCS output and an engineer's seal for a filed study.

## When to use which

| | Simulation | Ratings | Regional scale |
|---|---|---|---|
| Workflow | `yamls/general-sumo.yaml` | `yamls/general-ratings.yaml` | `yamls/general-matsim.yaml` |
| Tool | Eclipse SUMO, mesoscopic; open source | The project team's `traffic-study` tool: the Highway Capacity Manual's formulas; private | MATSim, agent-based; open source |
| Question | Does the area hold a game, at how many cars, where does the jam start and how far does it reach | Which intersections and ramps near the site fail, in which hour, by how much | How a region's travelers and the game's share the roads over a whole day |
| Area | About 170 square miles: freeways and main roads, out to O'Hare | The intersections and freeway ramps near the site, at three scales | Whatever the scenario covers; made for whole metropolitan regions |
| How | Follows every car through the evening; queues spill from road to road and drivers change route | Rates one intersection and one hour at a time, from lanes, signals and volumes | Gives every traveler a day plan and repeats the day until the plans settle |
| A case is | One draw of the uncertain assumptions, simulated without and with the game | One scenario with one demand case of the study | The scenario with one random seed |
| Gives | Animated maps, travel times, the number of cars at which the area locks up, how often it does | Level of service, delay and queue for each turn: the measures engineers and agencies ask for | Volumes and travel times per road and hour |
| Cannot give | A rating for each turn; an agency's measures | How a jam spreads through the network; travel times across the region | Anything about the stadium yet: it has no regional scenario and no game trips |
| Who can run it | Anyone: code and data are public | Only who can read the tool's private repository | Anyone, on a scenario of their own or MATSim's sample |
| State | Complete, with a report | Complete; the tool and its results are not here | The shell only, proven on MATSim's sample scenario |
| Read | [docs/sumo.md](docs/sumo.md) | [docs/ratings.md](docs/ratings.md) | [docs/matsim.md](docs/matsim.md) |

- **The simulation**, for questions about the area: can it take a game of this size, on
  which day and kickoff, how often it locks up over a range of assumptions, which towns and
  freeways the backup reaches, how much longer the trip to O'Hare takes. Also whenever the
  result must be public and repeatable by anyone.
- **The ratings**, for questions about a place: which intersection, turn or ramp near the
  site fails, how long its queue gets, whether a fix there is enough. Its results belong to
  the project team.
- **The regional scale**, once a regional scenario exists, for questions the other two
  cannot reach: travel across the whole metropolitan area on a game day. Today it runs a
  MATSim scenario that needs no code of its own as a study of cases, and nothing more.
- **More than one**, on the same game days, for anything reported as a finding. Where two
  tools agree, the finding rests on two independent methods; where they differ, show both.

## How they complement each other

- **Scale.** The simulation is wide and coarse, the ratings are narrow and exact, and the
  regional scale is wider still. The first says whether the area breaks and where it
  starts; the second what exactly fails near the site.
- **Blind spots.** The ratings take each intersection largely on its own, so they miss a
  queue that blocks the freeway behind it. The simulation has no lane-by-lane detail and
  no real signal plans, so it cannot say which turn fails. Each sees what the other cannot.
- **They share no code and no input files.** Each reads its own assumptions and none feeds
  another; they meet in a report.

## Layout

```
README.md                 this page
docs/                     one page per tool
common/game-day.json      the game day: the simulation reads it, and MATSim's game trips will
sumo/  ratings/  matsim/  each tool's code: what a run of that tool checks out
yamls/general-sumo.yaml  general-ratings.yaml  general-matsim.yaml
tests/general-sumo/  general-ratings/  general-matsim/     the tests and the rows of their launches
                          (the ratings' rows are not kept here)
scripts/                  helpers that run on your computer, not in a run
report/                   the simulation's technical report, its data and the scripts that build it
```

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
