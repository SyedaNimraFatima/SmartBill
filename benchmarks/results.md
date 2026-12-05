# Charge calculation benchmark

Machine: 2 CPUs; PostgreSQL query read verbatim from `views.home_view`. Median of 3 runs (row-wise: 1 run). Synthetic data, 150 companies x 4 products.

| Rows | PostgreSQL CTE/JOIN query | pandas, data already in memory | pandas incl. fetching rows from Postgres | Row-by-row Python | SQL vs pandas max diff |
|---:|---:|---:|---:|---:|---:|
| 100,000 | 0.20 s | 0.07 s | 0.64 s | 1.0 s | PKR 0.00 |
| 1,000,000 | 2.42 s | 0.66 s | 6.55 s | 10.1 s | PKR 0.01 |
| 2,000,000 | 2.75 s | 1.15 s | 13.05 s | 18.8 s | PKR 0.00 |

Row-by-row Python stands in for per-row spreadsheet formulas (look up the rate, compute the charge, accumulate).

At 2,000,000 rows: pandas on data already in memory is fastest (1.15 s vs 2.75 s for the SQL). Counting the time to fetch the rows from PostgreSQL, pandas takes 13.05 s, so the in-database query is 4.7x faster for data that lives in PostgreSQL. Largest SQL vs pandas difference on any company/product: PKR 0.01.
