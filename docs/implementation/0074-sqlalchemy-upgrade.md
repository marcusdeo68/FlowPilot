# Implementation 0074 — SQLAlchemy 2.1 dependency update

FlowPilot now locks SQLAlchemy 2.1.9 in place of 2.0.57. The package
requirement permits 2.0 and 2.1, and the application image installs
the version in `uv.lock`. This addresses Dependabot #40 on top of the
dependency refresh in 0071.

## Request and data path

The workspace storage factory normalizes the PostgreSQL URL to
`postgresql+psycopg`. Requests use synchronous SQLAlchemy Core
connections and transactions. Alembic applies the same versioned
migrations through that driver. For example, a hosted service with
pooling disabled still opens a connection per operation and returns it
through `NullPool`. The workspace scopes its queries and commits audit
events within the existing transaction boundaries.

SQLAlchemy 2.1 changes the default driver for bare PostgreSQL URLs and
requires Python 3.11 or later. FlowPilot already selects psycopg 3
explicitly and tests on Python 3.11 and 3.12. Updating the package and
lock entry keeps the connection and authorization logic in one place.
See the [upstream migration guide](https://docs.sqlalchemy.org/en/21/changelog/migration_21.html).

SQLAlchemy 2.1 also decodes percent escapes in the database name. In a
local parse probe, `team%2Fpilot` resolves to `team/pilot` on 2.1.9.
The previous release treated `%2F` as literal text. Operators with an
encoded database name should confirm which name PostgreSQL expects.

## Verification and limits

The targeted lock update changed the SQLAlchemy entry and FlowPilot
requirement metadata. The locked environment installed successfully,
the installed package check passed, and Alembic still reports
`0020_ai_usage` as its single head. Ruff, formatting, and Pyright
1.1.407 passed. The [status tracker](../STATUS.md) records the
PostgreSQL verification and independent audit.

The update requires no schema migration. The prior application image
can use the same schema if a deployment needs to roll back. Verify
packaged startup, migrations, and Chromium workflows on the candidate
before rollout.
