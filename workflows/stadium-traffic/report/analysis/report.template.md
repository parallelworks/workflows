# Game-day traffic at the proposed Bears stadium at Arlington Park

> Technical report, 18 December 2026, for the project team and the traffic engineer reviewing the work. It rests on workflow runs `{{run.mc}}`, `{{run.sweep}}`, `{{run.public}}` and `{{run.full}}` of the ACTIVATE workflow `stadium-traffic`, all at commit [{{sha}}]({{commit}}). It is a computing demonstration on public data, not an engineering study, and no traffic engineer has certified it.

## 1. Summary

- **What was run.** {{simulations}} vehicle-by-vehicle simulations of about {{area_sq_mi}} square miles around the site: {{runs_total}} game days, each compared with the same day without a game, over four kickoffs, two road networks and a range of assumptions.
- **The roads to the lots are the limit, not the gates.** On today's roads and driveways no simulated game put more than {{all.inflow_max.existing}} cars into the lots in any hour ({{all.inflow_max.ramps}} with direct IL-53 ramps). The central assumptions ask for {{screen.busiest}} in the busiest hour, and the Monte Carlo for {{mc.busiest}}.
- **Most game days lock up.** Traffic over the whole area falls below half its ordinary speed for at least half an hour in {{mc.monday_night.existing.locked}} of {{mc.monday_night.existing.runs}} Monday-night game days and {{mc.sunday_noon.existing.locked}} of {{mc.sunday_noon.existing.runs}} at Sunday noon. The area holds up to about {{limit.cars}} cars a game; the central assumptions bring {{screen.cars}}. For {{sweep.attendance}} people at {{a.people_per_car.mid}} per car and the other assumptions central, a car share of {{sweep.monday_night.existing.share_held}} holds and {{sweep.monday_night.existing.share_locked}} locks up, and traffic is a tenth slower from {{sweep.monday_night.existing.slow_share}}.
- **Where it starts.** In the quarter hour before the area locks up, the jam is on the freeways that bring fans in from the south, not at the gates: {{where.monday_night.freeway}} of the jammed lane-miles on a Monday night are freeway, mostly westbound I-90 and northbound I-290 and IL-53. After the game the roads that fail are the streets around the site.
- **Direct ramps are not enough.** Two-lane ramps from IL-53 into the lots raise the Monday-night limit from {{sweep.monday_night.existing.cars_at}} to {{sweep.monday_night.ramps.cars_at}} cars. With a full stadium and {{full.share}} coming by car, {{full.cars}} cars, all {{full.n}} game days lock up with or without them.
- **Assumptions decide it, not chance.** The car share and when fans arrive move the result most. Twenty seeds of one set of assumptions give the same outcome every time.
- **What this cannot support.** Minutes of delay or the reach of the jam once the area locks up, results for single intersections, and a forecast for the Bears' actual plan, whose site access and parking are not in the model (section 7).

## 2. What was done

Each **case** draws one value of every uncertain assumption and one random seed. For each kickoff it simulates the ordinary day and the same day with the game, before and after the game, with SUMO's mesoscopic model: every vehicle moves over {{road_segments}} road segments ({{lane_miles}} lane-miles) from Hoffman Estates to O'Hare. Both days share every everyday trip, so their difference is the game. A **game day** below is one case, kickoff and road network. Nothing is iterated to an equilibrium: a simulation is one day, and the spread comes from the seeds and the assumptions.

| Workflow run | Purpose | Kickoffs | Roads | Cases | Game days kept of made | Results written, UTC |
|---|---|---|---|--:|--:|---|
| `{{run.mc}}` | Monte Carlo: every assumption of section 4 varied by Latin hypercube | all four | today's, and with ramps | {{cases.mc}} | {{kept.mc}} of {{expected.mc}} | {{made.mc}} |
| `{{run.sweep}}` | Sweep: {{sweep.attendance}} people, car share {{sweep.share}}, the rest at central values | Monday night, Sunday noon | today's, and with ramps | {{cases.sweep}} | {{kept.sweep}} of {{expected.sweep}} | {{made.sweep}} |
| `{{run.full}}` | Full stadium: {{full.attendance}} people, {{full.share}} by car, central values, 20 seeds | Monday night | today's, and with ramps | {{cases.full}} | {{kept.full}} of {{expected.full}} | {{made.full}} |
| `{{run.public}}` | The May 2026 public report's demand: {{pub.attendance}} people, {{pub.share}} by car, {{pub.per_car}} per car, 20 seeds | Sunday noon | today's | {{cases.public}} | {{kept.public}} of {{expected.public}} | {{made.public}} |

A game day is left out when its ordinary day jams without a game ([rule]({{L.good}})): in the Monte Carlo, {{mc.dropped.thursday_night}} of {{cases.mc}} Thursday cases and {{mc.dropped.monday_night}} Monday case. The last two runs repeat one set of assumptions with 20 seeds; the sampler returns a single case when nothing varies, so their gate rate was given the range {{fixed.gate_rate}}, which changes nothing in the simulation.

Code, step by step: [roads]({{L.network}}), [everyday traffic]({{L.background}}), [signals]({{L.signals}}), [one simulated day]({{L.run_phase}}), [measures]({{L.metrics}}), [capacity screen]({{L.capacity}}), [benchmark]({{L.benchmark}}), [study table]({{L.collect}}), [workflow]({{L.yaml}}).

## 3. Data, and what it lacks

| Data | Source | Used for |
|---|---|---|
| Roads, lanes, speed limits, signals | OpenStreetMap, snapshot of 2026-12-17 | [the network]({{L.base_net}}); lanes [corrected]({{L.continuity}}) on short gaps and [raised]({{L.stage_site}}) where counted traffic exceeds the mapped capacity |
| Daily traffic counts, 2017 to 2025 | Illinois DOT; {{cal.counted}} counted directions [matched]({{L.match_counts}}) to the network | everyday traffic |
| Share of daily traffic by hour and weekday | FHWA TMAS 2023, Illinois urban stations, September to December | everyday traffic by hour |
| Population by census tract | US Census 2020 | where fans come from |
| Tables 2 and 4 of the public report of 22 May 2026 (Bommarito Consulting) | [as transcribed]({{L.report_streets}}) | recheck of its most loaded streets |

The model does not use hourly or turning counts, signal timing plans, a site and parking plan, data on where fans live, measured arrival curves of an NFL venue, or any count from an event day. The public report rechecked here is an independent desk study, not the Bears' own traffic study, which it describes as unpublished.

## 4. Assumptions

Ranges are those of the Monte Carlo, with the central value in brackets.

| # | Assumption | Value | Code |
|--:|---|---|---|
| 1 | People attending | {{a.attendance}} ({{a.attendance.mid}}) | [ranges]({{L.ranges}}) |
| 2 | Share arriving by car, ride-hail included | {{a.drive_share}} ({{a.drive_share.mid}}) | [cars]({{L.fans}}) |
| 3 | People per car | {{a.people_per_car}} ({{a.people_per_car.mid}}) | [cars]({{L.fans}}) |
| 4 | Planned arrival: a beta curve from 4.5 h before kickoff to 15 min after | mean {{a.arrival_lead_h}} h before ({{a.arrival_lead_h.mid}}, which puts {{screen.share}} of cars in the busiest hour) | [curve]({{L.beta}}) |
| 5 | Fans time their trip for free-flow traffic plus a fifth, and all drive to the lot of their parking pass | none gives up or leaves earlier | [trips]({{L.fan_trips}}) |
| 6 | Leaving: a gamma curve after a game of {{game_h}} h | mean {{a.exit_mean_h}} h after it ends ({{a.exit_mean_h.mid}}) | [trips]({{L.fan_trips}}) |
| 7 | Fans' homes: census tracts within 100 miles by population, thinning with distance; each enters the area on the road that gives the shortest trip | decay length {{a.fan_decay_miles}} miles ({{a.fan_decay_miles.mid}}) | [origins]({{L.gate_tables}}) |
| 8 | Site access: all cars park on site, through the racecourse's four driveways; no site plan is used | {{gate_lanes}} gate lanes: {{gates}}; parking never fills | [gates]({{L.gates}}), [site]({{L.add_site}}) |
| 9 | Cars per hour through one gate lane | {{a.gate_rate}} ({{a.gate_rate.mid}}) | [gate]({{L.gate_speed}}) |
| 10 | "With ramps": two-lane ramps between IL-53 and a west lot, both directions | {{ramp_lanes}} more gate lanes; an illustration, not a proposal | [ramps]({{L.ramp_gates}}) |
| 11 | Everyday traffic: the state's daily counts spread over the hours by the measured shares | times {{a.background}} ({{a.background.mid}}); today's level, nothing else built on the site | [fit]({{L.fit}}), [by hour]({{L.demand}}) |
| 12 | Other drivers who reroute around jams | {{a.nav_share}} ({{a.nav_share.mid}}); the rest keep their route and nobody stays home | [options]({{L.sumo}}) |
| 13 | Signals: no real plans. A {{cycle_s}} s cycle, green shared by the Highway Capacity Manual's critical movements | on game days a fixed plan within {{event_control_miles}} miles, timed with the fans added, stands in for police control | [timing]({{L.signal_time}}), [game day]({{L.game_plan}}) |
| 14 | Traffic model: SUMO mesoscopic, with the settings checked in section 5 | a vehicle stuck for {{teleport_s}} s is moved past the blockage | [settings]({{L.meso}}) |
| 15 | Kickoffs | Monday and Thursday 7:15 PM, Sunday noon and 3:25 PM | [games]({{L.scenarios}}) |
| 16 | **Busiest hour** | the most cars *wanting* to arrive in any 60 minutes | [measure]({{L.busiest}}) |
| 17 | **Locks up** | speed over the whole area below half that of the same day without a game, for half an hour | [measure]({{L.area}}) |
| 18 | **Fails** | level of service F for two quarter hours in a row: freeways above 45 cars per mile per lane, streets below 30% of free speed | [measure]({{L.failing}}) |
| 19 | **Limit** | the number of cars that best separates the game days that hold from those that lock up. The workflow counts the cars of the busiest hour; this report also counts all the cars of a game, by the same rule | [split]({{L.limit}}) |
| 20 | Capacity in the screen of section 6.1, cars per hour per lane | freeway {{cap.motorway}}, primary {{cap.primary}}, secondary {{cap.secondary}}, residential {{cap.residential}} | [table]({{L.capacity_per_lane}}) |

## 5. Checks

| Check | Result |
|---|---|
| [Simulator against the Highway Capacity Manual]({{L.benchmark}}): a freeway lane, a merge, and a lane at a signal with three green shares and a short approach | {{bench.n}} cases, {{bench.lo}} to {{bench.hi}} of the manual's capacity |
| [Everyday traffic against the counts]({{L.score}}) it was fitted to | GEH below 5 on {{cal.fit_geh5}} of the counted directions |
| The same on [roads held out of the fit]({{L.holdout}}), a fifth at a time | GEH below 5 on {{cal.held_geh5}}, median GEH {{cal.held_median_geh}}: traffic on roads without a count is poorly predicted |
| [Simulated ordinary day against the counts]({{L.check_counts}}), in one hour before kickoff | Monday {{check.monday_night.span}}: GEH below 5 on {{check.monday_night.geh5}} of directions, {{check.monday_night.total}} of the counted volume. Sunday {{check.sunday_noon.span}}: {{check.sunday_noon.geh5}}, {{check.sunday_noon.total}} |
| Ordinary day without a game | In its slowest quarter hour the area runs at {{ordinary_mph.monday_night}} mph before a Monday night kickoff and {{ordinary_mph.sunday_noon}} before a Sunday noon one. The ordinary Thursday evening jams on its own in {{mc.dropped.thursday_night}} of {{cases.mc}} cases, Monday in {{mc.dropped.monday_night}}, Sunday in none: the weekday evening peak has little slack in the model |
| Same assumptions, 20 seeds | Every seed locks up, in both sets and at the same time of day; fans not parked by kickoff range over {{full.late}} and {{pub.late}} (section 6.4) |
| Repeatability | {{check.repeat}} |
| Against a real event day | Not done: no event-day count was available |

## 6. Results

### 6.1 Before any simulation: demand against capacity

At the central assumptions a game brings {{screen.cars}} cars, {{screen.busiest}} of them wanting to arrive in the busiest hour. Added on their fastest routes to that hour's everyday traffic, they put {{screen.monday_night.after}} miles of road within 3 miles of the site over capacity on a Monday ({{screen.monday_night.before}} without a game) and {{screen.sunday_noon.after}} on a Sunday at noon ({{screen.sunday_noon.before}}), and ask the gates for {{screen.monday_night.gates}} of what they pass ([screen]({{L.capacity}})).

The same sum rechecks {{pub.streets}} of the streets the public report lists as most overloaded, with that report's cars and busiest-hour share, the mapped lanes and everyday traffic. Of these, {{pub.over}} stay over capacity, at {{pub.over_range}} times it: {{pub.over_names}}. The other {{pub.under}} do not, at {{pub.under_range}}: {{pub.under_names}}. The report gave each {{pub.report_capacity}} cars per hour; these {{pub.under}} are arterials of {{pub.under_lanes}} lanes each way, with a capacity of {{pub.under_capacity}} by assumption 20.

### 6.2 What gets in

![What wants in against what gets in](figures/fig1-what-gets-in.png)

*Figure 1. One mark per game day of `{{run.mc}}`.*

In the sweep the lots take in what arrives up to about {{sweep.monday_night.existing.gets_in}} cars in the busiest hour. Above that the inflow levels off (Figure 1): over the Monte Carlo it never passes {{mc.inflow_max.existing}} cars in an hour on today's roads, or {{mc.inflow_max.ramps}} with the ramps. The gates are not what holds it back: {{gate_lanes}} lanes at {{a.gate_rate}} cars an hour pass {{gates.capacity}}, and the gate rate moves no result (Table 5). The cars are held on the roads to the gates, so fans are late: {{mc.monday_night.existing.locked.late}} are not parked by kickoff in the Monday game days that lock up, {{mc.monday_night.existing.held.late}} in those that hold.

### 6.3 When the area locks up

![Area speed against the number of cars](figures/fig2-limit.png)

*Figure 2. One mark per game day. Colored: `{{run.sweep}}`, where only the car share varies. Gray: `{{run.mc}}` on today's roads, every assumption varied.*

{{mc.limits}}

*Table 1. Monte Carlo, `{{run.mc}}`; today's roads unless marked. Limit and wrong side: assumption 19.*

{{sweep.limits}}

*Table 2. Sweep, `{{run.sweep}}`: {{sweep.attendance}} people at {{a.people_per_car.mid}} per car, {{sweep.cars}} cars. No game day is on the wrong side.*

The area slows steadily as cars are added (Figure 2), so "locks up" is a line across a slope, not a cliff. With only the car share varying, a Monday night is first a tenth slower than without a game at about {{sweep.monday_night.existing.slow}} cars and locks up between {{sweep.monday_night.existing.cars_held}} and {{sweep.monday_night.existing.cars_locked}}. Sunday at noon, whose ordinary day has far more slack (section 5), locks up at almost the same number.

With every assumption varied, the number of cars per game separates the game days that hold from those that lock up better than the busiest hour's demand, the workflow's own measure: {{mc.cars_wrong}} game days on the wrong side for the Monday and Sunday kickoffs, against {{mc.wrong}}. That fits section 6.2: with the inflow capped, the backlog grows with every car, whenever it arrives. The limit on today's roads is {{mc.monday_night.existing.cars_at}} cars on Monday night and {{mc.sunday.cars_at}} on Sunday. Holding is not the same as unaffected: the Monday game days that hold run at {{mc.monday_night.existing.held.speed}} of ordinary speed in their worst half hour. Thursday night rests on {{mc.thursday_night.existing.runs}} of {{cases.mc}} cases, because the ordinary Thursday evening jams without a game in the others, and its limits are not reliable.

### 6.4 Two fixed sets of assumptions, 20 seeds each

{{fixed}}

*Table 3. Ranges are over the 20 seeds. Public report's demand: `{{run.public}}`. Full stadium: `{{run.full}}`.*

Both sets bring far more cars than the limit and lock up on every seed, and the seeds change the other results little. The full stadium is the case the team asked about: {{full.attendance}} people on a Monday night with {{full.share}} coming by car. The public report's demand is its center scenario, {{pub.cars}} cars with {{pub.busiest_share}} of them in the busiest hour; the model's kickoff is noon and the report's 1 PM. That report's 29,576 is two-way vehicle trips per game day in another of its scenarios (its page 12), not cars in an hour.

### 6.5 Where

![Where the roads jam](figures/fig3-where.png)

*Figure 3. Monday night on today's roads, `{{run.mc}}`. Left: the whole area in the quarter hour before it locks up, over the {{where.monday_night.runs}} game days that lock up. Right: around the site after the game, over all {{where.monday_night.after.runs}}.*

{{where.before}}

*Table 4. Lane-miles jammed only with a game in the quarter hour before the area locks up, in at least three quarters of the game days that lock up; today's roads, `{{run.mc}}`. Jammed: travel time above three times free flow.*

Before the game the jam builds on the freeway approach from the south. Just before the area locks up on a Monday night, {{where.monday_night.lane_miles}} lane-miles are jammed in at least three quarters of the game days that lock up: {{where.monday_night.freeway}} of them are freeway, {{where.monday_night.far}} lie 5 miles or more from the site, and {{where.monday_night.near}} of the {{where.near_total}} within a mile of it. Sunday at noon shows the same roads ({{where.sunday_noon.freeway}} freeway). The model then spreads the jam over the area; how far is its least reliable output (section 7).

After the game the picture is local. On Monday night {{where.monday_night.after.lane_miles}} lane-miles fail in half or more of the game days, all within {{where.monday_night.after.reach}} miles of the site: {{where.monday_night.after.names}}. After a Sunday noon game, when fans leave into afternoon traffic, it is {{where.sunday_noon.after.lane_miles}} lane-miles within {{where.sunday_noon.after.reach}} miles.

### 6.6 What moves the result

{{drivers}}

*Table 5. Rank correlation between each assumption and three results, Monday night on today's roads, `{{run.mc}}` ([method]({{L.drivers}})).*

The car share moves every result most. An earlier average arrival makes a Monday evening slower, which fits fans meeting the evening commute, and leaves fewer of them late. Attendance within its range, when fans leave and the gate rate barely matter.

### 6.7 Trips of people not going to the game

{{trips}}

*Table 6. Minutes, median over the game days of `{{run.mc}}` on today's roads, in each trip's worst quarter hour before the game ([method]({{L.probes}})). The columns for game days that lock up are not a forecast (section 7). After the game no trip gains more than {{trips.after_max}} minutes in the median.*

### 6.8 After the game, and the ramps

**After the game.** The lots are 90% empty {{mc.monday_night.existing.lots_empty}} hours after a Monday game (median {{mc.monday_night.existing.lots_empty.mid}}) and {{mc.sunday_noon.existing.lots_empty}} after a Sunday noon game (median {{mc.sunday_noon.existing.lots_empty.mid}}). Few roads fail only with the game: a median of {{mc.monday_night.existing.fail_after.mid}} road segments on Monday night, against {{mc.monday_night.existing.fail_before.mid}} before the game.

**The ramps.** Case by case in the Monte Carlo, the ramps keep the area from locking up in {{ramps.monday_night.freed}} of {{mc.monday_night.existing.locked}} Monday game days and {{ramps.sunday_noon.freed}} of {{mc.sunday_noon.existing.locked}} at Sunday noon, and never make a game day that holds lock up. They add a median of {{ramps.monday_night.inflow}} cars to the best hour's inflow on Monday and {{ramps.sunday_noon.inflow}} on Sunday, and the lots empty a median of {{ramps.monday_night.lots_empty}} and {{ramps.sunday_noon.lots_empty}} hours sooner. They also put the departing cars straight onto the freeway: road segments failing after a Sunday noon game go from a median of {{ramps.sunday_noon.fail_after}}. With a full stadium and {{full.share}} by car they change nothing that matters (Table 3).

## 7. What the study cannot support

- **Minutes of delay, queue lengths and the reach of the jam once the area locks up.** In the model, cars waiting for a full exit block every lane behind them, only {{a.nav_share}} of other drivers change route, nobody turns back, stays home or leaves earlier, and a vehicle stuck for {{teleport_s}} s is moved on. That a game day locks up, and at what demand, is the result. What happens after is not a forecast.
- **Any single intersection or street.** The model has no real signal plan, turning count or turn-lane survey, and it predicts traffic on roads without a count poorly (section 5). The road names in section 6.5 say where the model's jam builds, not which junction fails.
- **Weeknights as firmly as Sundays.** The model's weekday evening peak is close to jamming without a game (section 5), so a small load tips it. The Sunday results do not depend on that.
- **The Bears' plan.** Cars enter through today's racecourse driveways, since the model uses no site or parking plan, and the ramps are an illustration. Trains, shuttles, remote parking, ride-hail curbs, pedestrians and rail crossings are not modeled: the car share is an input, not a result.
- **A probability.** "{{mc.monday_night.existing.locked}} of {{mc.monday_night.existing.runs}}" counts game days drawn from ranges set by judgment. It says how much of that range locks up, not how often a real game would.
- **An opening year or the whole development.** Everyday traffic is today's counts, and nothing else on the site is added.
- **Costs, and a certified finding.** Nothing here prices a road improvement, and this is not a traffic impact study.

## 8. What to ask next

For the traffic engineer:

1. Is the freeway approach from the south, westbound I-90 to northbound IL-53, the first bottleneck? What do its ramps, the IL-53 exits at the site and the Euclid Avenue signals pass per hour? A freeway-facility or microscopic analysis of that stretch with real signal plans would test the result the rest depends on.
2. Does a queue from those exits block the IL-53 and I-90 mainlines, as the model has it, or only their right lanes? The answer decides whether "locks up" is an area-wide event or a long queue on one approach.
3. Is the weekday evening peak really as close to breakdown as the model has it? Measured evening speeds on IL-53 and I-90, and hourly counts near the site, would settle it.
4. Which arrival curve, car occupancy and car share should replace assumptions 2 to 4? They move the result most (section 6.6), and measured values from a suburban NFL stadium would narrow it more than more runs.
5. Is "below half the ordinary speed for half an hour" a useful failure measure, or should the next round report a standard one, such as queue length on IL-53 or delay per vehicle?

For the team:

6. Which question should the next round answer: how many cars the site can take, weeknight against Sunday, what a given road improvement buys, or the whole development in its opening year? Each needs different runs.
7. Should the model first be checked against a real event, such as a big race day at the old racecourse or another stadium with counts?

For the Bears, the Village and the State:

8. The traffic study, the site access and parking plan (driveways, gate lanes, spaces on and off site), the event traffic plan and the train service committed to. With those, assumptions 2 and 8 to 10 stop being guesses.

## 9. Runs and files

Each run's files are in `data/<run>/`, next to this report: `study.json` and `results.csv` as the run wrote them (one row per game day), `assumptions.txt` (the ranges it was given), and `roads.npz` with `roads.json`, the road summary `analysis/roads.py` made on the cluster. `data/stadium-traffic-00002/results.csv` is the earlier run's table, for the repeatability check. `analysis/build.py` fills every number of this report from those files and draws the figures. On the cluster a run's files are in `~/pw/jobs/stadium-traffic/<run number>/study/`, with the interactive map in `site/stadium-traffic.html`. The [README]({{L.readme}}) describes the model.
