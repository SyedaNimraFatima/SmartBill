# Charge calculation benchmark

Machine: 2 CPUs; PostgreSQL query read verbatim from `views.home_view`. Median of 3 runs (row-wise: 1 run). Synthetic data, 150 companies x 4 products.

| Rows | PostgreSQL CTE/JOIN query | pandas, data already in memory | pandas incl. fetching rows from Postgres | Row-by-row Python | SQL vs pandas max diff |
|---:|---:|---:|---:|---:|---:|
| 100,000 | 0.20 s | 0.07 s | 0.64 s | 1.0 s | PKR 0.00 |
| 1,000,000 | 2.42 s | 0.66 s | 6.55 s | 10.1 s | PKR 0.01 |
| 2,000,000 | 2.75 s | 1.15 s | 13.05 s | 18.8 s | PKR 0.00 |

Row-by-row Python stands in for per-row spreadsheet formulas (lookup the rate, compute the charge, accumulate). In-memory pandas is fastest once the data is already loaded, but the data lives in PostgreSQL: counting the fetch, the in-database query wins, and it also avoids holding 8M+ rows in the web server's memory. Max diff is rounding (<= PKR 0.01 per company/product).
