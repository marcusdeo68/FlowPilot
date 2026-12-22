# 0036b Measuring PostgreSQL title search

## What changed

[Title search](0036-work-title-search.md) finds the same titles as before, from an index
when that helps. The term arrives in the POST body, and both page routes call the same
work service filter after the membership check. Visibility, sort keys, cursors and the
extra row that detects another page are unchanged.

The filter was `strpos(lower(title), lower(term)) > 0`, which no index can serve. It is now
`lower(title) LIKE lower(pattern) ESCAPE '!'`. The pattern is the term between two `%`
signs, with `!`, `%` and `_` escaped, so they match themselves. For example, `Budget_`
becomes `%Budget!_%`, finds `Budget_draft` and excludes `BudgetXdraft`. Naming the escape
character also makes a backslash ordinary.

Migration `0036_title_trgm` adds two indexes and refreshes the table's statistics:

- `work_items_title_trgm`, a GIN index of the three-character sequences (trigrams) in each
  lowercase title. It gives candidate rows for a selective term, and PostgreSQL rechecks
  each one against the pattern.
- `work_items_page_order`, a B-tree on workspace, creation time and ID. A common term, or
  no term, stops as soon as the newest-first page is full.

## Why one filter, planned for each term

The first version kept `strpos` for terms without three consecutive letters or digits,
because such a pattern can make the trigram index read everything. Review found that this
made those searches slower than before. PostgreSQL cannot estimate how often `strpos`
matches and assumes a third of the rows, so it walked the page-order index through the
whole workspace looking for a match that was rare or missing. With `LIKE` it can see
that the pattern has no usable trigram and reads the table once, as before. It can also
use the index for terms such as `l z`, where the word boundary supplies a trigram.

That choice needs the actual term. On a pooled connection the driver prepares a query it
has repeated, and PostgreSQL may then reuse one plan for every term. A search therefore
sets `plan_cache_mode = force_custom_plan` for its own transaction. `SET LOCAL` ends with
the transaction, also after an error, so the next user of the connection gets the normal
setting. The only other statement it covers is the evidence lookup that follows the search.
The cost is one extra round trip per search. The Railway pilot opens a new connection per
request, so it never reached this case.

## Evidence

All local, PostgreSQL 17.12, synthetic rows, 2026-12-21 and 22, with other work running on the
same computer. Expect the times to vary; the blocks read are steadier.

**Same results.** 5,639 generated titles and 3,096 terms were compared in five database
locales (glibc `en_US.utf8`, `C`, ICU `en-US`, ICU `tr-TR`, and the built-in `C.UTF-8`).
They mix `%`, `_`, `!`, backslashes, quotes, spaces, one- and two-letter terms, combining
marks, `İ`, `ı`, `ß`, `ẞ`, Greek sigmas, ligatures, Chinese, Thai, Georgian and emoji.
The old filter, `LIKE` reading the table, and `LIKE` through the index returned the same
rows every time (about 200,000 matching pairs in each locale). A smaller version runs in
`tests/test_title_trgm.py`.

**Benchmark.** Server execution time in milliseconds for the first 21 rows, two warmups
and 31 samples. Blocks are for the last run.

| Rows | Term | Median before | After | p95 before | After | Blocks | Access after |
|---:|---|---:|---:|---:|---:|---:|---|
| 1,000 | OrChId | 1.098 | 0.143 | 1.343 | 0.211 | 23 / 11 | work_items_title_trgm |
| 1,000 | absentword | 1.063 | 1.075 | 2.229 | 1.329 | 23 / 23 | Seq Scan |
| 1,000 | review | 1.363 | 0.163 | 1.992 | 0.303 | 23 / 5 | work_items_page_order |
| 1,000 | ew | 1.533 | 0.165 | 3.708 | 0.231 | 23 / 5 | work_items_page_order |
| 1,000 | qx (no match) | 1.207 | 1.024 | 1.461 | 1.117 | 23 / 23 | Seq Scan |
| 10,000 | OrChId | 21.839 | 0.162 | 27.344 | 0.235 | 223 / 20 | work_items_title_trgm |
| 10,000 | absentword | 19.866 | 0.094 | 25.741 | 0.123 | 223 / 17 | work_items_title_trgm |
| 10,000 | review | 23.506 | 0.154 | 36.371 | 0.191 | 223 / 5 | work_items_page_order |
| 10,000 | ew | 20.256 | 0.155 | 35.837 | 0.189 | 223 / 5 | work_items_page_order |
| 10,000 | qx (no match) | 16.237 | 14.247 | 26.032 | 20.816 | 223 / 229 | Seq Scan |
| 100,000 | OrChId | 184.237 | 0.648 | 230.750 | 0.819 | 2269 / 114 | work_items_title_trgm |
| 100,000 | absentword | 152.754 | 0.122 | 179.605 | 0.240 | 2269 / 25 | work_items_title_trgm |
| 100,000 | review | 190.089 | 0.171 | 252.604 | 0.195 | 2269 / 6 | work_items_page_order |
| 100,000 | ew | 209.681 | 0.179 | 246.884 | 0.236 | 2269 / 6 | work_items_page_order |
| 100,000 | qx (no match) | 137.710 | 235.060 | 198.448 | 302.749 | 2269 / 2229 | Seq Scan |

**Terms with no usable trigram.** These cannot use the trigram index, so the old and new
versions both read the whole table. They were compared in pairs, one after the other, on
two databases with the same rows. The table gives the range of new time divided by old time
over the terms tried (`qx`, `zq` and `%` in every row, plus `q`, `!?` and `é` up to 100,000
rows). The server time is the query alone. The client time also has the extra round trip.

| Rows | Pairs | Server time, new / old | Client time, new / old | Plans, old / new |
|---:|---:|---:|---:|---|
| 1,000 | 60 | 0.85 to 0.99 | 1.08 to 1.45 | one process / one process |
| 10,000 | 40 | 0.83 to 1.00 | 0.98 to 1.15 | one process / one process |
| 100,000 | 21 | 1.33 to 1.97 | 1.31 to 1.81 | parallel / one process |
| 200,000 | 11 | 0.90 to 1.15 | 1.01 to 1.27 | parallel / parallel |

So around 100,000 rows such a search **is slower** than before: about 190 to 300 ms on the
server against 135 to 170 ms. It is not more work. Reading the same table in one
process took a minimum of 126 to 138 ms with `LIKE` and 135 to 143 ms with `strpos`. The old
estimate of a third of the rows made a parallel worker look worthwhile, and the better
estimate does not until the table is larger. At 1,000 rows the client difference was 2 to
9 ms through Docker Desktop on a busy computer.

**The rejected `strpos` branch.** With 100,000 rows stored in random order, a missing
two-letter term read 2,295 blocks before, 83,886 with the `strpos` branch (about 420 to
540 ms) and 2,295 now.

**The planning setting.** On one pooled connection, with 100,000 rows in creation order, a
two-letter search with three matches went from 158 to 437 ms once PostgreSQL reused one plan
for every term. With the setting it stayed near 130 ms. Planning the evidence lookup again
costs about 0.5 ms.

**Cost.** At 100,000 tasks the indexes take 7,831,552 and 5,914,624 bytes (13.1 MiB
together). Inserting 500 rows took a median 73 ms with them and 43 ms without.

Reproduce the table and the checks with [the isolated PostgreSQL
setup](0013-local-postgres-tests.md) and `FLOWPILOT_TEST_DATABASE_URL` naming a disposable
database that ends in `_test`:

```sh
python -m pytest -q -s tests/benchmark_title_search.py
python -m pytest -q tests/test_title_trgm.py tests/test_work_pages.py tests/test_work_sorting.py
```

## Deployment

The migration needs PostgreSQL 13 or later and the `pg_trgm` extension, which ships with
PostgreSQL and is marked trusted. A role that is not a superuser can install it if it has
CREATE on the database. An extension that is already installed is used where it is.

On Railway the pre-deploy command runs `alembic upgrade head` with the same
`FLOWPILOT_DATABASE_URL` as the app ([0032](0032-railway-pilot.md)). If the migration
fails, the new version does not start, so check that role's rights first. This query only reads:

```sql
SELECT current_user AS role,
       current_setting('server_version') AS version,
       (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) AS superuser,
       has_database_privilege(current_database(), 'CREATE') AS may_create_in_database,
       (SELECT bool_or(trusted) FROM pg_available_extension_versions WHERE name = 'pg_trgm')
           AS trigram_trusted,
       (SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
         WHERE e.extname = 'pg_trgm') AS trigram_installed_in,
       (SELECT has_schema_privilege(n.oid, 'USAGE') FROM pg_namespace n
         WHERE n.nspname = COALESCE((SELECT x.nspname FROM pg_extension e
             JOIN pg_namespace x ON x.oid = e.extnamespace WHERE e.extname = 'pg_trgm'),
             'public')) AS may_use_schema,
       (SELECT pg_get_userbyid(c.relowner) = current_user FROM pg_class c
         WHERE c.oid = to_regclass('work_items')) AS owns_work_items,
       (SELECT count(*) FROM work_items) AS work_items;
```

Deploy when `trigram_trusted` is not empty and either `superuser` is true, or
`owns_work_items` and `may_use_schema` are true together with `trigram_installed_in` being
set or both `may_create_in_database` and `trigram_trusted` being true. An empty
`trigram_trusted` means the server does not offer the extension.

The real Alembic command was run as a role that is not a superuser. Upgrade, downgrade and
a second upgrade passed when that role owned the database, when the extension was already
installed in `public` or another schema, and when `search_path` left out `public`. The upgrade
failed when the role lacked CREATE on the database and nothing was installed, when it could
not use the extension's schema, and when `public` did not exist. Each failure rolled back
completely: the schema stayed at 0035, which the running version expects.

Building the indexes blocks writes to work items until the migration commits; reads
continue. The longest blocked write was 0.2 to 0.35 seconds with 1,000 rows and 6 to 12
seconds with 100,000. Downgrading to `0035_ai_usage_candidates` removes both indexes and
leaves the extension, which other schemas may use.

## Limitations

- A rare or missing one- or two-letter term still reads the whole table, and around
  100,000 rows takes longer than before (see above).
- In a very large workspace, a filter that matches nothing can now be slower than before,
  because PostgreSQL walks the page-order index first. With 100,000 randomly ordered
  rows, a High priority filter with no matches went from about 100 to 420 ms. The
  unfiltered page went from about 170 to 0.2 ms.
- Sorting by due date or priority still collects every match before the first page.
- PostgreSQL does not remove unused trigrams from a GIN index. Three-character pieces of a
  deleted title can stay in the database files, without the title or its owner, until
  someone runs `REINDEX INDEX work_items_title_trgm`.
- These are local measurements. They do not include sign-in, evidence, the network or the
  browser, and they do not show Railway's speed.

## Next

Run the query above against the hosted database, then deploy in a quiet minute and
compare search times there. See [status](../STATUS.md) for what has been verified.
