"""All SQL lives here as named constants. Plain SQL, parameterized, no string formatting.

Fill these in as you build each tool (see PLAN.md).
"""

# Example shape, once the stops table exists:
# FIND_STOPS_NEAR = """
#     SELECT stop_id, stop_name, ST_Y(geom) AS lat, ST_X(geom) AS lon,
#            ST_Distance(geom::geography, ST_MakePoint(%(lon)s, %(lat)s)::geography)::int
#              AS distance_m
#     FROM stops
#     WHERE ST_DWithin(geom::geography, ST_MakePoint(%(lon)s, %(lat)s)::geography, %(radius_m)s)
#     ORDER BY distance_m
#     LIMIT %(limit)s
# """
