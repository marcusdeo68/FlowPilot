"""Allow deleting sign-in and session audit only after their retention period.

The audit tables stay immutable: UPDATE and TRUNCATE are always rejected, and
DELETE is accepted only when the parent record is past retention — a login
transaction 7 days after it expired, a browser session 30 days after it ended
(revoked or expired). The database checks this itself, so recent records can
never be removed.
"""

from alembic import op

revision = "0016_auth_retention"
down_revision = "0015_workspace_erasure"
branch_labels = None
depends_on = None

TRIGGERS = (
    ("login_transaction_audit", "login_transaction_audit_immutable"),
    ("browser_session_audit", "browser_session_audit_immutable"),
)


def upgrade():
    op.execute("""
        CREATE FUNCTION guard_auth_audit_delete() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF TG_TABLE_NAME = 'login_transaction_audit' THEN
                    IF EXISTS (SELECT 1 FROM login_transactions t
                               WHERE t.id = OLD.transaction_id
                                 AND t.expires_at < clock_timestamp() - interval '7 days') THEN
                        RETURN OLD;
                    END IF;
                ELSIF TG_TABLE_NAME = 'browser_session_audit' THEN
                    IF EXISTS (SELECT 1 FROM browser_sessions s
                               WHERE s.id = OLD.session_id
                                 AND LEAST(COALESCE(s.revoked_at, 'infinity'::timestamptz),
                                           to_timestamp(s.expires_at))
                                     < clock_timestamp() - interval '30 days') THEN
                        RETURN OLD;
                    END IF;
                END IF;
            END IF;
            RAISE EXCEPTION 'Audit events are append-only';
        END $$
    """)
    for table, trigger in TRIGGERS:
        op.execute(f"DROP TRIGGER {trigger} ON {table}")
        op.execute(f"""CREATE TRIGGER {trigger} BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION guard_auth_audit_delete()""")
    # Find expired rows without scanning the whole table.
    op.execute("CREATE INDEX ix_login_transactions_expires_at ON login_transactions (expires_at)")
    op.execute("CREATE INDEX ix_browser_sessions_expires_at ON browser_sessions (expires_at)")


def downgrade():
    op.execute("DROP INDEX ix_browser_sessions_expires_at")
    op.execute("DROP INDEX ix_login_transactions_expires_at")
    for table, trigger in TRIGGERS:
        op.execute(f"DROP TRIGGER {trigger} ON {table}")
        op.execute(f"""CREATE TRIGGER {trigger} BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION reject_audit_edit()""")
    op.execute("DROP FUNCTION guard_auth_audit_delete()")
