"""One row for each AI call, and the enquiry that allows it."""

import json

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

SPEAKERS = {"AI": "ai", "Buyer": "buyer"}


def turns_in(transcript: str | None) -> list[list[str]]:
    turns: list[list[str]] = []
    for line in (transcript or "").splitlines():
        who, _, text = line.partition(": ")
        if who in SPEAKERS:
            turns.append([SPEAKERS[who], text])
        elif turns:
            turns[-1][1] += f" {line}"
    return turns


def copy_old_calls() -> None:
    """Calls used to be stored as messages. Those rows stay as they are."""
    db = op.get_bind()
    old = db.execute(
        sa.text(
            "SELECT DISTINCT ON (lead_id) lead_id, seller_id, body, call_transcript, call_outcome,"
            " coalesce(call_duration_seconds, 0) AS seconds, sent_at"
            " FROM messages WHERE channel = 'voice' ORDER BY lead_id, sent_at"
        )
    )
    for row in old.mappings().all():
        answers, turns = json.loads(row["body"] or "{}"), turns_in(row["call_transcript"])
        status, outcome = row["call_outcome"] or "failed", None
        if status == "answered":
            status = "capped" if row["seconds"] >= 120 else "completed"
        if answers.keys() & {"quantity", "city", "needed_by"}:
            outcome = "qualified"
        elif any(who == "buyer" for who, _ in turns):
            outcome = "unclear"
        db.execute(
            sa.text(
                "INSERT INTO calls (lead_id, seller_id, provider, status, outcome, started_at,"
                " seconds, cost_rupees, answers, turns) VALUES (:lead_id, :seller_id, 'mock',"
                " :status, :outcome, :sent_at, :seconds, :cost, CAST(:answers AS jsonb),"
                " CAST(:turns AS jsonb))"
            ),
            {
                **{name: row[name] for name in ("lead_id", "seller_id", "sent_at", "seconds")},
                "status": status,
                "outcome": outcome,
                "cost": row["seconds"] * 3.5 / 60,
                "answers": json.dumps(answers),
                "turns": json.dumps(turns),
            },
        )


def upgrade() -> None:
    def id_column() -> sa.Column:
        new = sa.text("gen_random_uuid()")
        return sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=new)

    def link(name: str, table: str) -> sa.Column:
        key = sa.ForeignKey(f"{table}.id", ondelete="CASCADE")
        return sa.Column(name, UUID(as_uuid=True), key, nullable=False)

    def now(name: str) -> sa.Column:
        time = sa.DateTime(timezone=True)
        return sa.Column(name, time, nullable=False, server_default=sa.func.now())

    op.create_table(
        "calls",
        id_column(),
        link("lead_id", "leads"),
        link("seller_id", "sellers"),
        sa.Column(
            "followup_id", UUID(as_uuid=True), sa.ForeignKey("followups.id", ondelete="SET NULL")
        ),
        sa.Column("provider", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="dialing"),
        sa.Column("outcome", sa.Text),
        now("started_at"),
        sa.Column("seconds", sa.Integer, nullable=False, server_default="0"),
        sa.Column("cost_rupees", sa.Numeric(8, 4), nullable=False, server_default="0"),
        sa.Column("answers", JSONB, nullable=False, server_default="{}"),
        sa.Column("turns", JSONB, nullable=False, server_default="[]"),
        sa.UniqueConstraint("lead_id", name="uq_calls_lead"),
    )
    op.create_index("ix_calls_seller_started", "calls", ["seller_id", "started_at"])
    op.create_table(
        "call_consents",
        id_column(),
        link("lead_id", "leads"),
        link("seller_id", "sellers"),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("enquiry_id", sa.Text, nullable=False),
        sa.Column("query_type", sa.Text, nullable=False),
        sa.Column("enquired_at", sa.DateTime(timezone=True), nullable=False),
        now("created_at"),
        sa.UniqueConstraint("lead_id", name="uq_call_consents_lead"),
    )
    op.create_index("ix_call_consents_seller", "call_consents", ["seller_id", "enquired_at"])
    copy_old_calls()


def downgrade() -> None:
    op.drop_table("call_consents")
    op.drop_table("calls")
