"""The work title search index: its migration, and the filter that relies on it."""

import random

import pytest
from alembic import command
from flowpilot_api.work_service import Principal, _page_filters
from sqlalchemy import text

pytestmark = pytest.mark.postgres

# Pattern characters, words with and without a trigram, and letters whose case mapping,
# length or word-character class is unusual.
ATOMS = [
    *("%", "_", "\\", "!", "!!", "!%", "\\_", "'", '"', "-", ".", ":", " ", "\t", "\n", "\u00a0"),
    *("a", "B", "c", "I", "i", "k", "0", "ab", " cd ", "foo", "Foo", "Review", "50%", "Budget_"),
    *("\u0130", "\u0131", "\u00df", "\u1e9e", "\u017f", "\u212a", "\u00c5", "\u212b", "\ufb01"),
    *("\u00e9", "e\u0301", "\u00c9", "\u0301", "\u0307", "\u03a3", "\u03c3", "\u03c2", "\u01c5"),
    *("\u039f\u0394\u039f\u03a3", "\u6771", "\u6771\u4eac\u90fd", "\u200b", "\U0001f600", "\u0663"),
]


def test_search_returns_the_same_titles_as_a_plain_substring_test(setup):
    """The LIKE filter and strpos agree on every term, scanning the table or the index."""
    service, ws, _, users = setup
    rng = random.Random(36)

    def phrase(longest):
        return "".join(rng.choice(ATOMS) for _ in range(rng.randint(1, longest)))

    titles = sorted(t for t in {phrase(10) for _ in range(500)} if t.strip(" "))
    terms = {*ATOMS, *(phrase(4) for _ in range(150))}
    for title in rng.sample(titles, 150):
        start = rng.randrange(len(title))
        piece = title[start : start + rng.randint(1, 8)]
        terms.add(rng.choice((str.upper, str.lower, str.swapcase))(piece))
    terms = sorted(term for term in terms if term.strip())

    with service.engine.begin() as c:
        c.execute(
            text("""INSERT INTO work_items
                (id, workspace_id, creator_id, owner_id, kind, title, status, visibility)
                VALUES (gen_random_uuid(), :ws, :user, :user, 'task', :title, 'open', 'workspace')
            """),
            [{"ws": ws, "user": users["owner"], "title": title} for title in titles],
        )
        plain = text("""SELECT title FROM work_items
            WHERE strpos(lower(title), lower(:term)) > 0 ORDER BY id""")
        expected = {
            term: c.execute(plain, {"term": term.strip()}).scalars().all() for term in terms
        }
        assert sum(map(bool, expected.values())) > 100
        c.execute(text("SET LOCAL enable_indexscan = off"))
        for access, seqscan, bitmapscan in (
            ("Seq Scan on work_items", "on", "off"),
            ("Bitmap Index Scan on work_items_title_trgm", "off", "on"),
        ):
            c.execute(text(f"SET LOCAL enable_seqscan = {seqscan}"))
            c.execute(text(f"SET LOCAL enable_bitmapscan = {bitmapscan}"))
            for term in terms:
                sql, params, _ = _page_filters(
                    visibility=None, task_status=None, project_id=None, priority=None, q=term
                )
                query = f"SELECT title FROM work_items WHERE true{sql} ORDER BY id"
                assert c.execute(text(query), params).scalars().all() == expected[term], (
                    access,
                    ascii(term),
                )
            plan = c.execute(text("EXPLAIN " + query), params).scalars().all()
            assert any(access in line for line in plan), plan


def test_repeated_searches_on_one_connection_are_planned_for_their_term(setup):
    """A reused prepared statement must not settle on one plan for every term."""
    service, ws, _, _ = setup
    reader = Principal("test", "observer")
    for _ in range(12):
        service.list_work_page(reader, ws, q="zq")
        service.list_sorted_work_page(reader, ws, sort="due", q="zq")
    with service.engine.connect() as c:
        plans = c.execute(
            text("""SELECT custom_plans, generic_plans FROM pg_prepared_statements
                WHERE statement LIKE '%lower(title) LIKE%' AND statement NOT LIKE '%pg_prepared%'""")
        ).all()
    assert len(plans) == 2, "both page queries should have been prepared"
    assert all(custom > 5 and generic == 0 for custom, generic in plans), plans


@pytest.mark.parametrize("fails", [False, True])
def test_the_planning_setting_ends_with_the_search(setup, monkeypatch, fails):
    """The next user of a pooled connection gets the normal setting, also after an error."""
    service, ws, _, _ = setup
    reader = Principal("test", "observer")
    session = text("SELECT pg_backend_pid(), current_setting('plan_cache_mode')")
    during = []

    def evidence(connection, member, items):
        during.append(tuple(connection.execute(session).one()))
        if fails:
            raise RuntimeError("synthetic failure after the search")
        return items

    monkeypatch.setattr(service, "_with_evidence", evidence)
    for search in (
        lambda q: service.list_work_page(reader, ws, q=q),
        lambda q: service.list_sorted_work_page(reader, ws, sort="due", q=q),
    ):
        for q, mode in (("zq", "force_custom_plan"), ("  ", "auto")):
            if fails:
                with pytest.raises(RuntimeError, match="synthetic failure"):
                    search(q)
            else:
                search(q)
            with service.engine.connect() as c:
                pid, after = c.execute(session).one()
            assert during.pop() == (pid, mode)
            assert after == "auto"


def test_title_index_round_trip_keeps_shared_extension(pg):
    engine, config = pg
    index = text("""
        SELECT pg_get_indexdef(i.indexrelid)
        FROM pg_index i
        WHERE i.indexrelid = to_regclass('work_items_title_trgm')
          AND i.indrelid = 'work_items'::regclass AND i.indisvalid
    """)
    order = text("SELECT pg_get_indexdef(to_regclass('work_items_page_order'))")
    extension = text("SELECT oid FROM pg_extension WHERE extname = 'pg_trgm'")
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        definition = connection.execute(index).scalar_one()
        assert "USING gin" in definition
        assert "lower(" in definition and "title" in definition and "gin_trgm_ops" in definition
        ordering = connection.scalar(order)
        assert "(workspace_id, created_at DESC, id DESC)" in ordering
        oid = connection.execute(extension).scalar_one()

        command.downgrade(config, "0035_ai_usage_candidates")
        assert connection.scalar(order) is None
        assert connection.execute(index).scalar_one_or_none() is None
        assert connection.execute(extension).scalar_one() == oid

        command.upgrade(config, "head")
        assert connection.scalar(order) == ordering
        assert connection.execute(index).scalar_one() == definition
        assert connection.execute(extension).scalar_one() == oid


def test_title_index_finds_the_extension_in_another_schema(pg):
    engine, config = pg
    definition = text("SELECT pg_get_indexdef(to_regclass('work_items_title_trgm'))")
    with engine.connect() as connection, connection.begin() as transaction:
        config.attributes["connection"] = connection
        command.downgrade(config, "0035_ai_usage_candidates")
        connection.execute(text('CREATE SCHEMA "Shared ext"'))
        connection.execute(text('ALTER EXTENSION pg_trgm SET SCHEMA "Shared ext"'))
        command.upgrade(config, "head")
        assert '"Shared ext".gin_trgm_ops' in connection.scalar(definition)
        # The extension belongs to the whole test database, so leave it where it was.
        transaction.rollback()
