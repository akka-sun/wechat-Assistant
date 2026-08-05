from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from insightflow.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class SubscriptionRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "subscriptions"
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    topics: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False)
    negative_keywords: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    sources: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False)
    digest_cron: Mapped[str] = mapped_column(String(64))
    alert_threshold: Mapped[float] = mapped_column(Float, default=0.75)


class SourceRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "sources"
    kind: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(256))
    config: Mapped[dict] = mapped_column(JSONB, default=dict)
    cursor: Mapped[str | None] = mapped_column(Text)
    trust_score: Mapped[float] = mapped_column(Float, default=0.5)


class RawItemRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "raw_items"
    __table_args__ = (
        UniqueConstraint("source_id", "external_id", name="uq_raw_item_source_external"),
    )
    source_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("sources.id"))
    external_id: Mapped[str] = mapped_column(String(512))
    canonical_url: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    metadata_json: Mapped[dict] = mapped_column(JSONB, default=dict)


class EventClusterRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "event_clusters"
    topic: Mapped[str] = mapped_column(String(256), index=True)
    title: Mapped[str] = mapped_column(Text)
    item_ids: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)


class EvidenceRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "evidence"
    cluster_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("event_clusters.id"))
    url: Mapped[str] = mapped_column(Text)
    excerpt: Mapped[str] = mapped_column(Text)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source_kind: Mapped[str] = mapped_column(String(32))


class ResearchRunRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "research_runs"
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    cluster_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("event_clusters.id")
    )
    objective: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32))
    trace_id: Mapped[str] = mapped_column(String(64), unique=True)
    usage_json: Mapped[dict] = mapped_column(JSONB, default=dict)


class ClaimRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "claims"
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("research_runs.id"))
    text: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    evidence_ids: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)


class DigestRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "digests"
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("research_runs.id"))
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    output_type: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)


class FeedbackRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "feedback"
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    digest_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("digests.id"))
    kind: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)


class MemoryRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "memories"
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    memory_type: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32), index=True)
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    confidence: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MemoryVersionRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "memory_versions"
    __table_args__ = (UniqueConstraint("memory_id", "version", name="uq_memory_version"),)
    memory_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("memories.id"))
    version: Mapped[int] = mapped_column(Integer)
    content: Mapped[dict] = mapped_column(JSONB)
    evidence_ids: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)


class EpisodeRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "episodes"
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("research_runs.id"))
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    summary: Mapped[str] = mapped_column(Text)
    trajectory: Mapped[dict] = mapped_column(JSONB)
    feedback_summary: Mapped[dict] = mapped_column(JSONB, default=dict)


class SkillRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "skills"
    name: Mapped[str] = mapped_column(String(128), unique=True)
    status: Mapped[str] = mapped_column(String(32), index=True)
    active_version: Mapped[int | None] = mapped_column(Integer)
    rejected_hashes: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)


class SkillVersionRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "skill_versions"
    __table_args__ = (UniqueConstraint("skill_id", "version", name="uq_skill_name_version"),)
    skill_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("skills.id"))
    version: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(Text)
    triggers: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    required_tools: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    document: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), index=True)
    proposal_action: Mapped[str | None] = mapped_column(String(16))
    proposal_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    proposal_reason: Mapped[str | None] = mapped_column(Text)


class PolicyVersionRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "policy_versions"
    __table_args__ = (UniqueConstraint("user_id", "version", name="uq_policy_user_version"),)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32))
    policy: Mapped[dict] = mapped_column(JSONB)


class EvaluationRunRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "evaluation_runs"
    subject_type: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True))
    dataset_version: Mapped[str] = mapped_column(String(64))
    passed: Mapped[bool] = mapped_column(Boolean)
    metrics: Mapped[dict] = mapped_column(JSONB)


class DeliveryAttemptRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "delivery_attempts"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "event_cluster_id", "delivery_type", name="uq_delivery_business_key"
        ),
    )
    user_id: Mapped[str] = mapped_column(String(128))
    event_cluster_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("event_clusters.id")
    )
    delivery_type: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)


class RuntimeEventRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "runtime_events"
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    run_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("research_runs.id"))
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    step: Mapped[int | None] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)


class ContextArtifactRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "context_artifacts"
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    tool_name: Mapped[str] = mapped_column(String(128))
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64), unique=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    evidence_ids: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WeixinAccountRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "weixin_accounts"
    account_id: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    owner_id: Mapped[str | None] = mapped_column(String(256))
    cursor: Mapped[str] = mapped_column(Text, default="")
    context_token: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="ready")


class WeixinMessageRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "weixin_messages"
    __table_args__ = (
        UniqueConstraint("account_id", "message_id", name="uq_weixin_account_message"),
    )
    account_id: Mapped[str] = mapped_column(String(128), index=True)
    message_id: Mapped[str] = mapped_column(String(256))
    peer_id: Mapped[str] = mapped_column(String(256))
    direction: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(32))
    trace_id: Mapped[str] = mapped_column(String(64), index=True)


class WeixinConversationRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "weixin_conversations"
    account_id: Mapped[str] = mapped_column(String(128), index=True)
    user_id: Mapped[str] = mapped_column(String(256), index=True)
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    last_active_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class WeixinConversationMessageRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "weixin_conversation_messages"
    conversation_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("weixin_conversations.id", ondelete="CASCADE"),
        index=True,
    )
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
