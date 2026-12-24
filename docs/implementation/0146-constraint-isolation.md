# 0146 Checking the constraint on the right table

The [work deletion test](../../tests/test_work_deletion.py) checks that an
accepted proposal can survive deletion of its work item. The migration's
`task_proposals_work_accepted` constraint permits a null work reference and
requires an accepted proposal when the reference is present.

## Why another schema mattered

The [PostgreSQL fixture](0013-local-postgres-tests.md) migrates a fresh schema
and sets the connection's search path to it. PostgreSQL's `pg_constraint`
catalog still lists constraints from other schemas. On `7eef3e4`, a second
copy of the name made `scalar_one()` raise `MultipleResultsFound` even though
the migration was correct.

The query now matches both the name and `conrelid`, the identifier of the
table that owns the constraint. PostgreSQL resolves `'task_proposals'::regclass`
using this connection's search path. The test still requires exactly one row,
checks its definition and checks the full set of foreign keys to work items.

## Verification and scope

The test creates a temporary table with the same constraint name and a
different check in PostgreSQL's temporary schema. The table disappears at
transaction end. With that table present, the old query failed on a clean
database. The revised test passed there and all ten tests in the module passed
on a database containing leftover schemas.

In a disposable migrated schema, removing the real constraint raised
`NoResultFound`. Replacing it with just `CHECK (work_id IS NULL)` failed the
definition assertion. The temporary copy could not satisfy either check.

No application query, migration or deletion behavior changed. Database-wide
advisory locks still require separate databases for concurrent suites (FP-063).
For future catalog checks, identify the owning relation before inspecting its
constraints.
