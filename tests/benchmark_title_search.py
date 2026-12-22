"""Opt-in PostgreSQL benchmark. Run explicitly with pytest -s, never on user data."""

import json
from math import ceil
from statistics import median

import pytest
from flowpilot_api.work_service import _page_filters
from sqlalchemy import text

pytestmark = pytest.mark.postgres

INSERT = """
INSERT INTO work_items
 (id, workspace_id, creator_id, owner_id, kind, title, status, visibility, created_at,
  task_priority)
SELECT md5(i::text)::uuid, :ws, :actor, :actor, 'task',
       CASE WHEN i % 997 = 1 THEN 'Orchid renewal '
            WHEN i % 3 = 0 THEN 'Review proposal '
            ELSE 'Schedule meeting ' END || substr(md5(i::text), 1, 12),
       'open', CASE WHEN i % 7 = 0 THEN 'private' ELSE 'workspace' END,
       timestamp '2025-01-01' + i * interval '1 second', NULL
FROM generate_series(CAST(:start AS integer), CAST(:stop AS integer)) AS g(i)
"""
PAGE = """SELECT * FROM work_items WHERE workspace_id=:ws
          AND (visibility='workspace' OR creator_id=:viewer)"""
ORDER = " ORDER BY created_at DESC, id DESC LIMIT 21"
EXPLAIN = "EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, FORMAT JSON) "


def _plan_nodes(node):
    yield node.get("Index Name", node["Node Type"])
    for child in node.get("Plans", []):
        yield from _plan_nodes(child)


def _measure(c, sql, params):
    stmt = text(EXPLAIN + sql)
    samples = []
    for run in range(33):
        result = c.execute(stmt, params).scalar_one()[0]
        if run >= 2:
            samples.append(result["Execution Time"])
    plan = result["Plan"]
    return dict(
        median_ms=median(samples),
        p95_ms=sorted(samples)[ceil(0.95 * len(samples)) - 1],
        blocks=plan["Shared Hit Blocks"] + plan["Shared Read Blocks"],
        plan=list(_plan_nodes(plan)),
    )


@pytest.mark.parametrize("size", [1_000, 10_000, 100_000])
def test_title_search_benchmark(setup, size):
    service, ws, _, users = setup
    data = dict(ws=ws, actor=users["owner"], viewer=users["member"])
    with service.engine.begin() as c:
        # Reuse exactly the migrated index definition within this fixture schema.
        assert c.scalar(text("SELECT current_schema()")).startswith("fp_test_")
        ordering = c.scalar(text("SELECT pg_get_indexdef('work_items_page_order'::regclass)"))
        c.execute(text("DROP INDEX work_items_page_order"))
        ddl = c.scalar(text("SELECT pg_get_indexdef('work_items_title_trgm'::regclass)"))
        c.execute(text("DROP INDEX work_items_title_trgm"))
        c.execute(text(INSERT), dict(data, start=1, stop=size))
        c.execute(text("ANALYZE work_items"))
        expected = {}
        results = {}
        for indexed in (False, True):
            if indexed:
                c.exec_driver_sql(ddl)
                c.exec_driver_sql(ordering)
                c.execute(text("ANALYZE work_items"))
            metrics = {}
            for term in ("OrChId", "absentword", "review", "ew", "qx"):
                if indexed:
                    predicate, values, _ = _page_filters(
                        visibility=None, task_status=None, project_id=None, priority=None, q=term
                    )
                else:
                    predicate = " AND strpos(lower(title), lower(:title_query)) > 0"
                    values = {"title_query": term}
                sql = PAGE + predicate + ORDER
                params = {**data, **values}
                ids = [row.id for row in c.execute(text(sql), params)]
                if not indexed:
                    expected[term] = ids
                assert ids == expected[term]
                metrics[term] = _measure(c, sql, params)
            if indexed:
                metrics["order_bytes"] = c.scalar(
                    text("SELECT pg_relation_size('work_items_page_order')")
                )
                metrics["index_bytes"] = c.scalar(
                    text("SELECT pg_relation_size('work_items_title_trgm')")
                )
            results[indexed] = metrics

        # Only insert after both read phases. Rolled-back tuples can still affect scans.
        for indexed in (True, False):
            if not indexed:
                c.execute(text("DROP INDEX work_items_page_order"))
                c.execute(text("DROP INDEX work_items_title_trgm"))
            metrics = results[indexed]
            writes = []
            for batch in range(6):
                start = size + 1 + batch * 500
                with c.begin_nested() as savepoint:
                    result = c.execute(
                        text(EXPLAIN + INSERT), dict(data, start=start, stop=start + 499)
                    ).scalar_one()[0]
                    writes.append(result["Execution Time"])
                    savepoint.rollback()
            metrics["insert_500_median_ms"] = median(writes[1:])
            print(json.dumps(dict(rows=size, indexed=indexed, **metrics)), flush=True)
