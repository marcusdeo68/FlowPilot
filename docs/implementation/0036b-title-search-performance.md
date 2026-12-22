# 0036b Measuring PostgreSQL title search

## What changed

[Title search](0036-work-title-search.md) still accepts a literal substring in
the POST body. Both page routes call the same work service filter after the
membership check. For terms with three consecutive letters or digits the
filter binds a lowercase-comparable LIKE pattern. It escapes the escape
character first, then percent and underscore. Searching for `Budget_` finds
`Budget_draft` and excludes `BudgetXdraft`. Short or punctuation-only
terms keep strpos because they can lack a useful trigram. Visibility, sort
keys, cursor validation and the extra row used to detect another page remain
unchanged.

A GIN index maps three-character sequences in lowercase titles to candidate
rows. PostgreSQL rechecks the pattern. This helped rare matches, but on an
early 100,000-row run the frequent term review still touched 2,272 blocks.
A B-tree ordered by workspace, creation time and ID lets a frequent match
stop as soon as the newest-first page fills. ANALYZE collects statistics on
the expression so the planner can choose between those strategies. With
both indexes and fresh statistics the same frequent query touched six blocks.

## Reproduce

Use [the isolated PostgreSQL setup](0013-local-postgres-tests.md) with
FLOWPILOT_TEST_DATABASE_URL pointing to a disposable database ending in
`_test`. Run from the repository root with the project environment active.

```sh
python -m pytest -q -s tests/benchmark_title_search.py
python -m pytest -q tests/test_title_trgm.py tests/test_work_pages.py tests/test_work_sorting.py
```

The opt-in benchmark runs in a fresh migrated fixture schema per size. It
removes both new indexes, seeds deterministic task IDs, timestamps and
titles in one workspace and analyzes the table. Every seventh task is
private to another creator. It measures the old predicate, rebuilds both
indexes from the migrated definitions, analyzes again and compares the
same ordered first 21 IDs. This exercises the page SQL and current predicate
builder with the visibility condition. It excludes token validation,
membership lookup, evidence hydration, networking and browser rendering.

## Evidence

Local PostgreSQL 17.12, 2026-12-21, base 394bf15 with migration 0036.
Each cell uses server execution time in milliseconds from EXPLAIN (ANALYZE,
BUFFERS, TIMING OFF, FORMAT JSON), two warmups and 31 samples. The p95 is
the 30th ordered sample. Blocks are shared hits plus reads for the final
plan, before / after. Other local tests were running, so expect variation.

| Rows | Term | Median before | After | p95 before | After | Blocks | Final access |
|---:|---|---:|---:|---:|---:|---:|---|
| 1,000 | OrChId | 0.914 | 0.124 | 1.108 | 0.149 | 23 / 11 | work_items_title_trgm |
| 1,000 | absentword | 0.951 | 0.929 | 1.111 | 1.108 | 23 / 23 | Seq Scan |
| 1,000 | review | 1.112 | 0.147 | 1.413 | 0.196 | 23 / 5 | work_items_page_order |
| 1,000 | ew | 1.275 | 0.165 | 1.613 | 0.262 | 23 / 5 | work_items_page_order |
| 10,000 | OrChId | 9.061 | 0.183 | 18.983 | 0.267 | 223 / 20 | work_items_title_trgm |
| 10,000 | absentword | 8.105 | 0.090 | 9.376 | 0.213 | 223 / 17 | work_items_title_trgm |
| 10,000 | review | 10.678 | 0.149 | 13.726 | 0.239 | 223 / 5 | work_items_page_order |
| 10,000 | ew | 11.926 | 0.146 | 19.835 | 0.190 | 223 / 5 | work_items_page_order |
| 100,000 | OrChId | 73.476 | 0.622 | 104.409 | 0.763 | 2269 / 114 | work_items_title_trgm |
| 100,000 | absentword | 60.897 | 0.107 | 78.922 | 0.212 | 2269 / 25 | work_items_title_trgm |
| 100,000 | review | 77.738 | 0.146 | 99.786 | 0.220 | 2269 / 6 | work_items_page_order |
| 100,000 | ew | 77.689 | 0.161 | 108.136 | 0.228 | 2269 / 6 | work_items_page_order |

At 100,000 tasks the two indexes occupied 7,831,552 and 5,914,624 bytes
(13.1 MiB combined). A 500-row insert took a median 41.125 ms without them
and 59.004 ms with them. At 1,000 rows those medians were 24.021 and 58.716 ms,
and at 10,000 rows 37.256 and 74.500 ms. Inserts ran indexed first with
one warmup and five measured batches per configuration, each rolled back.
Rollback can leave dead tuples. These estimates exclude commits and later
GIN cleanup. The trade-off favors repeated reads in a large workspace.

The two-character term is frequent here. A rare short term can still scan
many rows. Small datasets, deeper cursors, different title distributions,
many workspaces, prepared generic plans and other sort orders may behave
differently. A single local run cannot establish production latency.

## Deployment and verification

Alembic revision `0036_title_trgm` needs PostgreSQL with pg_trgm available.
A database administrator can install the extension first. Otherwise the
migration role needs permission to install it in public. Existing extension
schemas are resolved from the catalog. Schedule the regular index builds in
a quiet window because they can block writes. Apply `alembic upgrade head`
before starting the new API. Downgrading to `0035_ai_usage_candidates`
removes both indexes and leaves the shared extension in place.

The regression tests cover literal escaping on both routes, privacy, cursor
ordering and upgrade/downgrade. See [status](../STATUS.md) for verification
limits. Next, compare end-to-end latency and sustained writes on realistic
multi-workspace data before extrapolating to the hosted pilot.
