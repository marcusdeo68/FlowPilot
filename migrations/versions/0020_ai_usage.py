"""Store AI suggestion consent and usage metadata, never the text.

``ai_consents`` records which disclosure version an account accepted.
``ai_usage`` records one row per model call: a reservation is inserted before
the call and settled after it. Rows hold no workspace and no text; they are
deleted 90 days after creation (decision 0035).
"""

from alembic import op

revision = "0020_ai_usage"
down_revision = "0019_pilot_feedback"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE ai_consents (
            user_id uuid PRIMARY KEY REFERENCES users (id),
            disclosure_version smallint NOT NULL CHECK (disclosure_version >= 1),
            granted_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE ai_usage (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL REFERENCES users (id),
            request_id uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            settled_at timestamptz,
            model varchar(100) NOT NULL,
            prompt_version varchar(20) NOT NULL,
            reserved_microusd bigint NOT NULL CHECK (reserved_microusd >= 0),
            cost_microusd bigint CHECK (cost_microusd >= 0),
            input_tokens integer CHECK (input_tokens >= 0),
            output_tokens integer CHECK (output_tokens >= 0),
            latency_ms integer CHECK (latency_ms >= 0),
            outcome varchar(20) CHECK (outcome IN (
                'proposed', 'abstained', 'none', 'invalid_output', 'unavailable',
                'misconfigured', 'provider_error', 'discarded', 'failed'
            )),
            UNIQUE (user_id, request_id),
            CHECK ((settled_at IS NULL) = (outcome IS NULL)),
            CHECK ((settled_at IS NULL) = (cost_microusd IS NULL))
        )
    """)
    op.execute("CREATE INDEX ix_ai_usage_created ON ai_usage (created_at)")
    op.execute("CREATE INDEX ix_ai_usage_user_created ON ai_usage (user_id, created_at DESC)")


def downgrade():
    op.execute("LOCK TABLE ai_usage, ai_consents IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM ai_usage) OR EXISTS (SELECT 1 FROM ai_consents) THEN
                RAISE EXCEPTION 'Cannot downgrade while AI consent or usage exists'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("DROP TABLE ai_usage")
    op.execute("DROP TABLE ai_consents")
