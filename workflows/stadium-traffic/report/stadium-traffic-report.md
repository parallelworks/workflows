# Game-day traffic at the proposed Bears stadium at Arlington Park

> Technical report, 18 December 2026, for the project team and the traffic engineer reviewing the work. It rests on workflow runs `stadium-traffic-00005`, `stadium-traffic-00006`, `stadium-traffic-00007` and `stadium-traffic-00008` of the ACTIVATE workflow `stadium-traffic`, all at commit [acae9e2](https://github.com/parallelworks/workflows/commit/acae9e29f681a7230baf2f8254ccce44a2167237). It is a computing demonstration on public data, not an engineering study, and no traffic engineer has certified it.

## 1. Summary

- **What was run.** 1,832 vehicle-by-vehicle simulations of about 170 square miles around the site: 604 game days, each compared with the same day without a game, over four kickoffs, two road networks and a range of assumptions.
- **The roads to the lots are the limit, not the gates.** On today's roads and driveways no simulated game put more than 4,081 cars into the lots in any hour (4,707 with direct IL-53 ramps). The central assumptions ask for 8,955 in the busiest hour, and the Monte Carlo for 2,007 to 12,100.
- **Most game days lock up.** Traffic over the whole area falls below half its ordinary speed for at least half an hour in 39 of 47 Monday-night game days and 36 of 48 at Sunday noon. The area holds up to about 9,200 to 11,000 cars a game; the central assumptions bring 17,222. For 75,000 people at 2.7 per car and the other assumptions central, a car share of 34% holds and 36% locks up, and traffic is a tenth slower from 18%.
- **Where it starts.** In the quarter hour before the area locks up, the jam is on the freeways that bring fans in from the south, not at the gates: 78% of the jammed lane-miles on a Monday night are freeway, mostly westbound I-90 and northbound I-290 and IL-53. After the game the roads that fail are the streets around the site.
- **Direct ramps are not enough.** Two-lane ramps from IL-53 into the lots raise the Monday-night limit from 9,600 to 11,400 cars. With a full stadium and 70% coming by car, 19,444 cars, all 20 game days lock up with or without them.
- **Assumptions decide it, not chance.** The car share and when fans arrive move the result most. Twenty seeds of one set of assumptions give the same outcome every time.
- **What this cannot support.** Minutes of delay or the reach of the jam once the area locks up, results for single intersections, and a forecast for the Bears' actual plan, whose site access and parking are not in the model (section 7).

## 2. What was done

Each **case** draws one value of every uncertain assumption and one random seed. For each kickoff it simulates the ordinary day and the same day with the game, before and after the game, with SUMO's mesoscopic model: every vehicle moves over 16,497 road segments (2,688 lane-miles) from Hoffman Estates to O'Hare. Both days share every everyday trip, so their difference is the game. A **game day** below is one case, kickoff and road network. Nothing is iterated to an equilibrium: a simulation is one day, and the spread comes from the seeds and the assumptions.

| Workflow run | Purpose | Kickoffs | Roads | Cases | Game days kept of made | Results written, UTC |
|---|---|---|---|--:|--:|---|
| `stadium-traffic-00005` | Monte Carlo: every assumption of section 4 varied by Latin hypercube | all four | today's, and with ramps | 48 | 348 of 384 | 2026-12-18 16:39 |
| `stadium-traffic-00006` | Sweep: 75,000 people, car share 10% to 55%, the rest at central values | Monday night, Sunday noon | today's, and with ramps | 40 | 160 of 160 | 2026-12-18 16:32 |
| `stadium-traffic-00008` | Full stadium: 75,000 people, 70% by car, central values, 20 seeds | Monday night | today's, and with ramps | 20 | 40 of 40 | 2026-12-18 16:42 |
| `stadium-traffic-00007` | The May 2026 public report's demand: 60,000 people, 80% by car, 3 per car, 20 seeds | Sunday noon | today's | 20 | 20 of 20 | 2026-12-18 16:36 |

A game day is left out when its ordinary day jams without a game ([rule](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/collect.py#L225)): in the Monte Carlo, 17 of 48 Thursday cases and 1 Monday case. The last two runs repeat one set of assumptions with 20 seeds; the sampler returns a single case when nothing varies, so their gate rate was given the range 850 to 850.001, which changes nothing in the simulation.

Code, step by step: [roads](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/network.py), [everyday traffic](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/background.py), [signals](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/signals.py), [one simulated day](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/simulate.py#L204-L258), [measures](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/metrics.py), [capacity screen](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/capacity.py), [benchmark](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/benchmark.py), [study table](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/collect.py), [workflow](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/yamls/general.yaml).

## 3. Data, and what it lacks

| Data | Source | Used for |
|---|---|---|
| Roads, lanes, speed limits, signals | OpenStreetMap, snapshot of 2026-12-17 | [the network](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/network.py#L23-L30); lanes [corrected](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/network.py#L74-L95) on short gaps and [raised](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/network.py#L310-L336) where counted traffic exceeds the mapped capacity |
| Daily traffic counts, 2017 to 2025 | Illinois DOT; 1,184 counted directions [matched](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/network.py#L203-L276) to the network | everyday traffic |
| Share of daily traffic by hour and weekday | FHWA TMAS 2023, Illinois urban stations, September to December | everyday traffic by hour |
| Population by census tract | US Census 2020 | where fans come from |
| Tables 2 and 4 of the public report of 22 May 2026 (Bommarito Consulting) | [as transcribed](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/data/report_streets.csv) | recheck of its most loaded streets |

The model does not use hourly or turning counts, signal timing plans, a site and parking plan, data on where fans live, measured arrival curves of an NFL venue, or any count from an event day. The public report rechecked here is an independent desk study, not the Bears' own traffic study, which it describes as unpublished.

## 4. Assumptions

Ranges are those of the Monte Carlo, with the central value in brackets.

| # | Assumption | Value | Code |
|--:|---|---|---|
| 1 | People attending | 55,000 to 75,000 (62,000) | [ranges](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/yamls/general.yaml#L422-L430) |
| 2 | Share arriving by car, ride-hail included | 30% to 90% (75%) | [cars](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/simulate.py#L99-L107) |
| 3 | People per car | 2.3 to 3.3 (2.7) | [cars](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/simulate.py#L99-L107) |
| 4 | Planned arrival: a beta curve from 4.5 h before kickoff to 15 min after | mean 1.1 to 2.8 h before (1.6, which puts 52% of cars in the busiest hour) | [curve](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/simulate.py#L110-L116) |
| 5 | Fans time their trip for free-flow traffic plus a fifth, and all drive to the lot of their parking pass | none gives up or leaves earlier | [trips](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/simulate.py#L219-L236) |
| 6 | Leaving: a gamma curve after a game of 3.2 h | mean 0.5 to 1 h after it ends (0.7) | [trips](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/simulate.py#L219-L236) |
| 7 | Fans' homes: census tracts within 100 miles by population, thinning with distance; each enters the area on the road that gives the shortest trip | decay length 20 to 60 miles (40) | [origins](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/simulate.py#L67-L97) |
| 8 | Site access: all cars park on site, through the racecourse's four driveways; no site plan is used | 9 gate lanes: Euclid Ave at Salt Creek Ln 2, Euclid Ave main drive 3, Wilke Rd 2, Rohlwing Rd 2; parking never fills | [gates](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/config.json#L36-L89), [site](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/network.py#L127-L155) |
| 9 | Cars per hour through one gate lane | 600 to 1,100 (850) | [gate](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/simulate.py#L163-L165) |
| 10 | "With ramps": two-lane ramps between IL-53 and a west lot, both directions | 4 more gate lanes; an illustration, not a proposal | [ramps](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/config.json#L90-L127) |
| 11 | Everyday traffic: the state's daily counts spread over the hours by the measured shares | times 0.92 to 1.05 (1); today's level, nothing else built on the site | [fit](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/background.py#L82-L105), [by hour](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/background.py#L151-L156) |
| 12 | Other drivers who reroute around jams | 10% to 40% (30%); the rest keep their route and nobody stays home | [options](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/simulate.py#L168-L182) |
| 13 | Signals: no real plans. A 120 s cycle, green shared by the Highway Capacity Manual's critical movements | on game days a fixed plan within 2 miles, timed with the fans added, stands in for police control | [timing](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/signals.py#L75-L135), [game day](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/simulate.py#L48-L65) |
| 14 | Traffic model: SUMO mesoscopic, with the settings checked in section 5 | a vehicle stuck for 60 s is moved past the blockage | [settings](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/simulate.py#L19-L21) |
| 15 | Kickoffs | Monday and Thursday 7:15 PM, Sunday noon and 3:25 PM | [games](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/config.json#L171-L192) |
| 16 | **Busiest hour** | the most cars *wanting* to arrive in any 60 minutes | [measure](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/metrics.py#L49-L52) |
| 17 | **Locks up** | speed over the whole area below half that of the same day without a game, for half an hour | [measure](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/metrics.py#L94-L110) |
| 18 | **Fails** | level of service F for two quarter hours in a row: freeways above 45 cars per mile per lane, streets below 30% of free speed | [measure](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/metrics.py#L11-L18) |
| 19 | **Limit** | the number of cars that best separates the game days that hold from those that lock up. The workflow counts the cars of the busiest hour; this report also counts all the cars of a game, by the same rule | [split](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/collect.py#L53-L66) |
| 20 | Capacity in the screen of section 6.1, cars per hour per lane | freeway 2,200, primary 900, secondary 800, residential 400 | [table](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/config.json#L129-L145) |

## 5. Checks

| Check | Result |
|---|---|
| [Simulator against the Highway Capacity Manual](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/benchmark.py): a freeway lane, a merge, and a lane at a signal with three green shares and a short approach | 6 cases, +0.6% to +4.7% of the manual's capacity |
| [Everyday traffic against the counts](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/background.py#L112-L117) it was fitted to | GEH below 5 on 94% of the counted directions |
| The same on [roads held out of the fit](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/background.py#L140-L144), a fifth at a time | GEH below 5 on 33%, median GEH 7.5: traffic on roads without a count is poorly predicted |
| [Simulated ordinary day against the counts](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/collect.py#L92-L119), in one hour before kickoff | Monday 5 to 6 PM: GEH below 5 on 84% of directions, 90% of the counted volume. Sunday 10 to 11 AM: 85%, 86% |
| Ordinary day without a game | In its slowest quarter hour the area runs at 28 to 34 mph before a Monday night kickoff and 38 to 39 before a Sunday noon one. The ordinary Thursday evening jams on its own in 17 of 48 cases, Monday in 1, Sunday in none: the weekday evening peak has little slack in the model |
| Same assumptions, 20 seeds | Every seed locks up, in both sets and at the same time of day; fans not parked by kickoff range over 53% to 58% and 52% to 54% (section 6.4) |
| Repeatability | 192 of the 192 Monday-night and Sunday-noon game days of `stadium-traffic-00005` equal, in every column of `results.csv`, those of the earlier run `stadium-traffic-00002`: the same seed and model code, another layout of the jobs |
| Against a real event day | Not done: no event-day count was available |

## 6. Results

### 6.1 Before any simulation: demand against capacity

At the central assumptions a game brings 17,222 cars, 8,955 of them wanting to arrive in the busiest hour. Added on their fastest routes to that hour's everyday traffic, they put 6 miles of road within 3 miles of the site over capacity on a Monday (0 without a game) and 4.5 on a Sunday at noon (0), and ask the gates for 115% of what they pass ([screen](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/capacity.py)).

The same sum rechecks 10 of the streets the public report lists as most overloaded, with that report's cars and busiest-hour share, the mapped lanes and everyday traffic. Of these, 5 stay over capacity, at 1.03 to 6.12 times it: West Hawthorne Street, North Wilke Road, North Chicago Avenue, Kirchoff Road, Campbell Street. The other 5 do not, at 0.46 to 0.99: West Euclid Avenue, West Northwest Highway, East Northwest Highway, North Meacham Road, West Central Road. The report gave each 700 cars per hour; these 5 are arterials of 1.4 to 4.1 lanes each way, with a capacity of 1,091 to 3,251 by assumption 20.

### 6.2 What gets in

![What wants in against what gets in](figures/fig1-what-gets-in.png)

*Figure 1. One mark per game day of `stadium-traffic-00005`.*

In the sweep the lots take in what arrives up to about 2,100 cars in the busiest hour. Above that the inflow levels off (Figure 1): over the Monte Carlo it never passes 4,081 cars in an hour on today's roads, or 4,707 with the ramps. The gates are not what holds it back: 9 lanes at 600 to 1,100 cars an hour pass 5,400 to 9,900, and the gate rate moves no result (Table 5). The cars are held on the roads to the gates, so fans are late: 22% to 68% are not parked by kickoff in the Monday game days that lock up, 1% to 30% in those that hold.

### 6.3 When the area locks up

![Area speed against the number of cars](figures/fig2-limit.png)

*Figure 2. One mark per game day. Colored: `stadium-traffic-00006`, where only the car share varies. Gray: `stadium-traffic-00005` on today's roads, every assumption varied.*

| Kickoff | Game days | Lock up | Limit, cars per game | On the wrong side | Limit, cars in the busiest hour | On the wrong side | With the ramps: lock up | limit, cars per game | on the wrong side |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| Monday night | 47 | 39 | 9,400 | 1 | 4,300 | 5 | 34 | 10,500 | 3 |
| Thursday night | 31 | 27 | 9,000 | 1 | 2,500 | 3 | 25 | 9,400 | 0 |
| Sunday noon | 48 | 36 | 11,000 | 2 | 4,600 | 3 | 26 | 13,800 | 6 |
| Sunday 3:25 PM | 48 | 39 | 10,000 | 1 | 4,300 | 3 | 35 | 11,300 | 1 |

*Table 1. Monte Carlo, `stadium-traffic-00005`; today's roads unless marked. Limit and wrong side: assumption 19.*

| Kickoff | Roads | Game days | Lock up | Most cars that hold | Fewest that lock up | Car share that holds | Car share that locks up | A tenth slower from, cars |
|---|---|--:|--:|--:|--:|--:|--:|--:|
| Monday night | today's roads | 40 | 18 | 9,342 | 9,899 | 34% | 36% | 4,901 |
| Monday night | with the ramps | 40 | 12 | 11,292 | 11,573 | 41% | 42% | 6,103 |
| Sunday noon | today's roads | 40 | 19 | 9,089 | 9,342 | 33% | 34% | 4,901 |
| Sunday noon | with the ramps | 40 | 11 | 11,573 | 11,879 | 42% | 43% | 6,793 |

*Table 2. Sweep, `stadium-traffic-00006`: 75,000 people at 2.7 per car, 2,805 to 15,248 cars. No game day is on the wrong side.*

The area slows steadily as cars are added (Figure 2), so "locks up" is a line across a slope, not a cliff. With only the car share varying, a Monday night is first a tenth slower than without a game at about 4,900 cars and locks up between 9,342 and 9,899. Sunday at noon, whose ordinary day has far more slack (section 5), locks up at almost the same number.

With every assumption varied, the number of cars per game separates the game days that hold from those that lock up better than the busiest hour's demand, the workflow's own measure: 1 to 2 game days on the wrong side for the Monday and Sunday kickoffs, against 3 to 5. That fits section 6.2: with the inflow capped, the backlog grows with every car, whenever it arrives. The limit on today's roads is 9,400 cars on Monday night and 10,000 to 11,000 on Sunday. Holding is not the same as unaffected: the Monday game days that hold run at 53% to 97% of ordinary speed in their worst half hour. Thursday night rests on 31 of 48 cases, because the ordinary Thursday evening jams without a game in the others, and its limits are not reliable.

### 6.4 Two fixed sets of assumptions, 20 seeds each

| | Public report's demand, Sunday noon, today's roads | Full stadium, Monday night, today's roads | Full stadium, Monday night, with the ramps |
|---|--:|--:|--:|
| Cars | 16,000 | 19,444 | 19,444 |
| Cars wanting to arrive in the busiest hour | 10,332 to 10,567 | 10,082 to 10,281 | 10,082 to 10,281 |
| Game days that lock up | 20 of 20 | 20 of 20 | 20 of 20 |
| The area locks up at | 10:45 AM | 5:30 PM | 5:15 PM to 5:30 PM |
| Area speed in the worst half hour, share of ordinary | 28% to 32% | 19% to 25% | 19% to 26% |
| Most cars into the lots in any hour | 3,200 to 3,390 | 2,984 to 3,414 | 3,019 to 4,046 |
| Fans not parked by kickoff | 52% to 54% | 53% to 58% | 54% to 65% |
| Lots 90% empty, hours after the game | 4.1 to 4.4 | 4.3 | 3.1 to 3.4 |

*Table 3. Ranges are over the 20 seeds. Public report's demand: `stadium-traffic-00007`. Full stadium: `stadium-traffic-00008`.*

Both sets bring far more cars than the limit and lock up on every seed, and the seeds change the other results little. The full stadium is the case the team asked about: 75,000 people on a Monday night with 70% coming by car. The public report's demand is its center scenario, 16,000 cars with 65% of them in the busiest hour; the model's kickoff is noon and the report's 1 PM. That report's 29,576 is two-way vehicle trips per game day in another of its scenarios (its page 12), not cars in an hour.

### 6.5 Where

![Where the roads jam](figures/fig3-where.png)

*Figure 3. Monday night on today's roads, `stadium-traffic-00005`. Left: the whole area in the quarter hour before it locks up, over the 39 game days that lock up. Right: around the site after the game, over all 47.*

| Road | Monday night: lane-miles | Sunday noon: lane-miles | Miles from the site |
|---|--:|--:|--:|
| I-90 (Jane Addams Tollway), westbound | 33 | 26 | 2.6 to 10.8 |
| I-290 / IL-53, northbound | 10 | 2 | 2.5 to 4.8 |
| I-90 (Jane Addams Tollway), eastbound | 9 | 11 | 2.9 to 4.3 |
| IL-53, northbound | 5 | 11 | 1.2 to 2.6 |
| North Roselle Road, northbound | 4 | 1 | 3.9 to 4.5 |
| I-294 (Tri-State Tollway), southbound | 3 | 0 | 10.1 |

*Table 4. Lane-miles jammed only with a game in the quarter hour before the area locks up, in at least three quarters of the game days that lock up; today's roads, `stadium-traffic-00005`. Jammed: travel time above three times free flow.*

Before the game the jam builds on the freeway approach from the south. Just before the area locks up on a Monday night, 91 lane-miles are jammed in at least three quarters of the game days that lock up: 78% of them are freeway, 29 lie 5 miles or more from the site, and 2 of the 98 within a mile of it. Sunday at noon shows the same roads (93% freeway). The model then spreads the jam over the area; how far is its least reliable output (section 7).

After the game the picture is local. On Monday night 3 lane-miles fail in half or more of the game days, all within 1.7 miles of the site: West Euclid Avenue, Rohlwing Road, Industrial Avenue, Hicks Road, North Wilke Road. After a Sunday noon game, when fans leave into afternoon traffic, it is 18 lane-miles within 3.7 miles.

### 6.6 What moves the result

| Assumption | Area speed before the game, share of ordinary | Fans not parked by kickoff | Time to empty the lots |
|---|--:|--:|--:|
| Share arriving by car | -0.76 | +0.66 | +0.91 |
| Average arrival, hours before kickoff | -0.57 | -0.39 | +0.15 |
| People per car | -0.06 | -0.34 | -0.15 |
| Share of other drivers who reroute | +0.27 | -0.15 | -0.02 |
| Everyday traffic relative to the counts | -0.23 | -0.01 | -0.05 |
| How far fans travel (distance decay, miles) | +0.09 | +0.17 | +0.08 |
| People attending | -0.03 | +0.08 | +0.06 |
| Average departure, hours after the game | -0.02 | -0.06 | +0.03 |
| Cars per hour through one gate lane | -0.03 | -0.02 | -0.02 |

*Table 5. Rank correlation between each assumption and three results, Monday night on today's roads, `stadium-traffic-00005` ([method](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/collect.py#L73-L89)).*

The car share moves every result most. An earlier average arrival makes a Monday evening slower, which fits fans meeting the evening commute, and leaves fewer of them late. Attendance within its range, when fans leave and the gate rate barely matter.

### 6.7 Trips of people not going to the game

| Trip | Monday night: ordinary day | extra when it holds | extra when it locks up | Sunday noon: ordinary day | extra when it holds | extra when it locks up |
|---|--:|--:|--:|--:|--:|--:|
| Downtown Arlington Heights to O'Hare | 17 | +3 | +5 | 17 | +3 | +5 |
| Downtown Palatine to O'Hare | 19 | +1 | +9 | 19 | +1 | +10 |
| Chicago (I-90 at Cumberland) to Woodfield | 12 | +12 | +36 | 13 | +9 | +24 |
| Chicago (I-90 at Cumberland) to downtown Palatine | 17 | +10 | +28 | 18 | +10 | +23 |
| Palatine to Northwest Community Hospital | 10 | +1 | +3 | 10 | +1 | +1 |
| Rolling Meadows to downtown Arlington Heights | 6 | +2 | +2 | 6 | +2 | +2 |
| I-290 at Elk Grove to Lake Cook Rd on IL-53 | 14 | +6 | +15 | 14 | +4 | +13 |

*Table 6. Minutes, median over the game days of `stadium-traffic-00005` on today's roads, in each trip's worst quarter hour before the game ([method](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/app/metrics.py#L38-L46)). The columns for game days that lock up are not a forecast (section 7). After the game no trip gains more than 2 minutes in the median.*

### 6.8 After the game, and the ramps

**After the game.** The lots are 90% empty 1.6 to 4.3 hours after a Monday game (median 3.6) and 1.8 to 4.4 after a Sunday noon game (median 4.0). Few roads fail only with the game: a median of 37 road segments on Monday night, against 1,159 before the game.

**The ramps.** Case by case in the Monte Carlo, the ramps keep the area from locking up in 5 of 39 Monday game days and 10 of 36 at Sunday noon, and never make a game day that holds lock up. They add a median of 409 cars to the best hour's inflow on Monday and 694 on Sunday, and the lots empty a median of 1.0 and 0.3 hours sooner. They also put the departing cars straight onto the freeway: road segments failing after a Sunday noon game go from a median of 141 to 988. With a full stadium and 70% by car they change nothing that matters (Table 3).

## 7. What the study cannot support

- **Minutes of delay, queue lengths and the reach of the jam once the area locks up.** In the model, cars waiting for a full exit block every lane behind them, only 10% to 40% of other drivers change route, nobody turns back, stays home or leaves earlier, and a vehicle stuck for 60 s is moved on. That a game day locks up, and at what demand, is the result. What happens after is not a forecast.
- **Any single intersection or street.** The model has no real signal plan, turning count or turn-lane survey, and it predicts traffic on roads without a count poorly (section 5). The road names in section 6.5 say where the model's jam builds, not which junction fails.
- **Weeknights as firmly as Sundays.** The model's weekday evening peak is close to jamming without a game (section 5), so a small load tips it. The Sunday results do not depend on that.
- **The Bears' plan.** Cars enter through today's racecourse driveways, since the model uses no site or parking plan, and the ramps are an illustration. Trains, shuttles, remote parking, ride-hail curbs, pedestrians and rail crossings are not modeled: the car share is an input, not a result.
- **A probability.** "39 of 47" counts game days drawn from ranges set by judgment. It says how much of that range locks up, not how often a real game would.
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

Each run's files are in `data/<run>/`, next to this report: `study.json` and `results.csv` as the run wrote them (one row per game day), `assumptions.txt` (the ranges it was given), and `roads.npz` with `roads.json`, the road summary `analysis/roads.py` made on the cluster. `data/stadium-traffic-00002/results.csv` is the earlier run's table, for the repeatability check. `analysis/build.py` fills every number of this report from those files and draws the figures. On the cluster a run's files are in `~/pw/jobs/stadium-traffic/<run number>/study/`, with the interactive map in `site/stadium-traffic.html`. The [README](https://github.com/parallelworks/workflows/blob/acae9e29f681a7230baf2f8254ccce44a2167237/workflows/stadium-traffic/README.md) describes the model.
