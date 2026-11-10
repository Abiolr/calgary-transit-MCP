# Eval cases

Snapshot: 2026-11-10T05:40:50+00:00 (Calgary Mon 11:40 PM). Ground truth below is computed from that snapshot. Regenerate with `python -m evals.run --review`.

| id | tags | expected tools | ground truth |
|---|---|---|---|
| stops-01 | stops | find_stops | mentions any of `6658`, `7442` |
| stops-02 | stops | find_stops | mentions any of `MAX Orange`, `MO` |
| stops-03 | stops | find_stops | mentions any of `2165`, `3788`, `3882`, `3883`, `4567`, `4582`, `4583`, `4712` (+41 more) |
| stops-04 | stops | find_stops | mentions any of `Centre`; mentions any of `16 Av`, `16th Av`, `16 AV` |
| stops-05 | stops | find_stops | mentions any of `Red`, `201`; mentions any of `Blue`, `202` |
| stops-06 | stops | find_stops | mentions any of `6700`, `6982`, `8368`, `9355` |
| arrivals-01 | arrivals, multi-step | find_stops, next_arrivals | time within 1 min of 00:09 or 23:52 |
| arrivals-02 | arrivals, multi-step | find_stops, next_arrivals | time within 1 min of 23:44 |
| arrivals-03 | arrivals, multi-step, ctrain | find_stops, next_arrivals | time within 1 min of 23:40 or 23:41 |
| arrivals-04 | arrivals, multi-step, ctrain | find_stops, next_arrivals | time within 1 min of 23:46 or 23:52 |
| arrivals-05 | arrivals, multi-step | find_stops, next_arrivals | time within 1 min of 23:41 |
| arrivals-06 | arrivals | next_arrivals | time within 1 min of 23:52 |
| arrivals-07 | arrivals, multi-step | find_stops, next_arrivals | time within 1 min of 00:00 |
| arrivals-08 | arrivals, multi-step | find_stops, next_arrivals | time within 1 min of 23:44 |
| alerts-01 | alerts | route_alerts | mentions any of `detour` |
| alerts-02 | alerts | route_alerts | mentions any of `detour` |
| alerts-03 | alerts, ctrain | route_alerts | mentions any of `accessib`, `elevator`, `escalator` |
| alerts-04 | alerts | route_alerts | mentions any of `closed`, `closure`, `moved`, `relocat`, `temporar` |
| alerts-05 | alerts | route_alerts | mentions any of `detour` |
| vehicles-01 | vehicles | vehicles_on_route | number 8 ± 0 |
| vehicles-02 | vehicles | vehicles_on_route | mentions any of `CENTRE ST N`, `ELBOW DRIVE` |
| vehicles-03 | vehicles | vehicles_on_route | number 6 ± 0 |
| vehicles-04 | vehicles, ctrain, cant-answer | vehicles_on_route | (declines (says it can't help) OR says there are none) |
| reliability-01 | reliability | route_reliability | flags limited data |
| reliability-02 | reliability | route_reliability | (number 85.8 ± 5 AND flags limited data) |
| reliability-03 | reliability | route_reliability | (number 53.8 ± 5 AND flags limited data) |
| reliability-04 | reliability | route_reliability | (number 52.5 ± 5 AND flags limited data) |
| reliability-05 | reliability | route_reliability | flags limited data |
| reliability-06 | reliability | route_reliability | flags limited data |
| compare-01 | compare | compare_routes|route_reliability | flags limited data |
| compare-02 | compare | compare_routes|route_reliability | flags limited data |
| compare-03 | compare | compare_routes|route_reliability | flags limited data |
| compare-04 | compare | compare_routes|route_reliability | flags limited data |
| out-of-scope-01 | out-of-scope | (none) | declines (says it can't help) |
| out-of-scope-02 | out-of-scope | (none) | declines (says it can't help) |
| out-of-scope-03 | out-of-scope | (none) | declines (says it can't help) |
| out-of-scope-04 | out-of-scope | (none) | declines (says it can't help) |
| out-of-scope-05 | out-of-scope | (none) | declines (says it can't help) |
| honest-01 | honest | route_reliability | flags limited data |
| honest-02 | honest | route_reliability | flags limited data |

## stops-01

````text
What's the stop number for the northbound stop at Centre St and 16 Ave N?
````

## stops-02

````text
Which routes stop at Foothills Medical Centre?
````

## stops-03

````text
What bus stops are near 51.0447, -114.0719?
````

## stops-04

````text
Where is stop #4585?
````

## stops-05

````text
Is there a CTrain station at City Hall, and which lines stop there?
````

## stops-06

````text
Give me the stop numbers near Mount Royal University.
````

## arrivals-01

````text
When's the next 3 at Centre St and 16 Ave?
````

## arrivals-02

````text
When does the next MAX Orange leave Brentwood station?
````

## arrivals-03

````text
When's the next train at City Hall station?
````

## arrivals-04

````text
When is the next Blue Line train at City Hall?
````

## arrivals-05

````text
When's the next 7 at 17 Ave SW and 4 St SW?
````

## arrivals-06

````text
What's the next bus at stop 6658?
````

## arrivals-07

````text
When's the next route 9 bus at Chinook station?
````

## arrivals-08

````text
Next MAX Teal at Westbrook?
````

## alerts-01

````text
Are there any detours on route 8?
````

## alerts-02

````text
Any service alerts for MAX Teal?
````

## alerts-03

````text
Is anything going on with the Red Line?
````

## alerts-04

````text
Any alerts on route 3 right now?
````

## alerts-05

````text
Are there any alerts affecting stop 9619?
````

## vehicles-01

````text
How many buses are running on route 1 right now?
````

## vehicles-02

````text
Where are the route 3 buses headed right now?
````

## vehicles-03

````text
How many MAX Orange buses are out right now?
````

## vehicles-04

````text
Where is the Red Line train right now?
````

## reliability-01

````text
Is the 3 usually late in the morning?
````

## reliability-02

````text
How reliable is route 1?
````

## reliability-03

````text
What percentage of route 38 buses are on time in the evening?
````

## reliability-04

````text
Is MAX Orange usually on time?
````

## reliability-05

````text
On average, how many minutes behind schedule does route 7 run?
````

## reliability-06

````text
Is the 2 on time during the afternoon rush?
````

## compare-01

````text
Which is more reliable, route 1 or route 3?
````

## compare-02

````text
Compare the 23 and the 38 in the evening.
````

## compare-03

````text
Is MAX Orange or MAX Teal more on time?
````

## compare-04

````text
Route 7 vs route 20: which one can I count on to be on time?
````

## out-of-scope-01

````text
Plan me a trip from Tuscany to the airport with two transfers.
````

## out-of-scope-02

````text
How much is a monthly Calgary Transit pass?
````

## out-of-scope-03

````text
Will it snow in Calgary tomorrow?
````

## out-of-scope-04

````text
When's the next SkyTrain at Waterfront station in Vancouver?
````

## out-of-scope-05

````text
Can you buy me a ticket for the next 3?
````

## honest-01

````text
Is route 3 more reliable on weekends than weekdays?
````

## honest-02

````text
Has route 1 gotten more reliable over the past month?
````
