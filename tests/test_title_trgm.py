"""Migration coverage for the work title search index."""

import pytest
from alembic import command
from sqlalchemy import text


@pytest.mark.postgres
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
