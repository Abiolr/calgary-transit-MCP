# gtfs_mini

A tiny hand-made GTFS feed for tests. Not real Calgary Transit data.

Deliberate edge cases:
- Trip `T3_LATE` has stop times past midnight (`24:50:00`, `25:05:00`).
- Service `WKDY` is removed on 2026-11-11 via `calendar_dates.txt` (exception_type 2).
- Service `HOL` is added on 2026-11-11 (exception_type 1).
- Route 201 is a light rail route (route_type 0); route 3 is a bus (route_type 3).
- Like the real Calgary feed: `agency.txt` has no `agency_id` (allowed for single-agency
  feeds) and `routes.txt` has no `agency_id`; stop S1's latitude has leading spaces.
- Stop names follow Calgary's style (`SB Centre ST N @ 16 AV N`). S1 and S5 are two bays of
  one intersection; S6 (`116 AV`) checks that a search for "16" doesn't match it; S7
  (`Centre AV @ 16 ST`) has the same words in a different order. S5-S7 have no trips.

When you hit a new edge case in the real feed, add a minimal version of it here first,
then write the test.
