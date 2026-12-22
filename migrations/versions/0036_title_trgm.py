"""Index literal, case-insensitive work title searches."""

from alembic import op

revision = "0036_title_trgm"
down_revision = "0035_ai_usage_candidates"
branch_labels = None
depends_on = None


def upgrade():
    # Extensions are database-wide. Parallel migrations can have unrelated
    # search paths, including disposable test schemas. Serialize first install
    # only and reuse an existing installation in its actual namespace.
    op.execute("""
        DO $migration$
        DECLARE
            extension_schema name;
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_catalog.pg_extension WHERE extname = 'pg_trgm') THEN
                PERFORM pg_catalog.pg_advisory_xact_lock(736035, 36);
                CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;
            END IF;
            SELECT n.nspname INTO STRICT extension_schema
              FROM pg_catalog.pg_extension e
              JOIN pg_catalog.pg_namespace n ON n.oid = e.extnamespace
             WHERE e.extname = 'pg_trgm';
            EXECUTE pg_catalog.format(
                'CREATE INDEX work_items_title_trgm ON work_items USING gin '
                '(pg_catalog.lower(title) %I.gin_trgm_ops)', extension_schema);
        END
        $migration$;
    """)
    # Common matches can stop at the page limit in the existing keyset order.
    op.execute("""
        CREATE INDEX work_items_page_order
        ON work_items (workspace_id, created_at DESC, id DESC)
    """)
    # Collect expression statistics before the first search on an existing deployment.
    op.execute("ANALYZE work_items")


def downgrade():
    op.execute("DROP INDEX work_items_page_order")
    # Other schemas and applications may rely on the shared extension.
    op.execute("DROP INDEX work_items_title_trgm")
