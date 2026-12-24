import uuid
from datetime import datetime, timezone
from sqlalchemy import (
    String, DateTime, Integer, ForeignKey, Text, JSON, UniqueConstraint,
    Boolean, Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db import Base

def now_utc():
    return datetime.now(timezone.utc)

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    salesforce_user_id: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    salesforce_org_id: Mapped[str | None] = mapped_column(String(30), nullable=True)
    username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    instance_url: Mapped[str] = mapped_column(String(500))
    access_token_enc: Mapped[str] = mapped_column(Text)
    refresh_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_expiry: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)
    campaigns: Mapped[list["Campaign"]] = relationship(back_populates="owner", cascade="all, delete-orphan")

class AudienceMetricsJob(Base):
    __tablename__ = "audience_metrics_jobs"
    __table_args__ = (Index("ix_audience_metrics_jobs_user_created", "user_id", "created_at"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    processed_contacts: Mapped[int] = mapped_column(Integer, default=0)
    total_contacts: Mapped[int] = mapped_column(Integer, default=0)
    progress_percent: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)


class Campaign(Base):
    __tablename__ = "campaigns"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    owner_salesforce_user_id: Mapped[str] = mapped_column(String(30), index=True)
    name: Mapped[str] = mapped_column(String(255))
    channel: Mapped[str] = mapped_column(String(20), default="EMAIL")
    status: Mapped[str] = mapped_column(String(30), default="DRAFT", index=True)
    filters: Mapped[dict] = mapped_column(JSON, default=dict)
    salesforce_fields: Mapped[dict] = mapped_column(JSON, default=dict)
    lookback_days: Mapped[int] = mapped_column(Integer, default=90)
    salesforce_campaign_id: Mapped[str | None] = mapped_column(String(30), nullable=True, index=True)
    sync_status: Mapped[str] = mapped_column(String(20), default="PENDING")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)
    owner: Mapped[User] = relationship(back_populates="campaigns")
    contacts: Mapped[list["CampaignContact"]] = relationship(back_populates="campaign", cascade="all, delete-orphan")
    activities: Mapped[list["ActivityEvent"]] = relationship(back_populates="campaign", cascade="all, delete-orphan")
    cadence: Mapped["CampaignCadence | None"] = relationship(back_populates="campaign", cascade="all, delete-orphan", uselist=False)
    runs: Mapped[list["CampaignRun"]] = relationship(back_populates="campaign", cascade="all, delete-orphan")
    audit_events: Mapped[list["CampaignAudit"]] = relationship(back_populates="campaign", cascade="all, delete-orphan")

class CampaignContact(Base):
    __tablename__ = "campaign_contacts"
    __table_args__ = (UniqueConstraint("campaign_id", "salesforce_contact_id", name="uq_campaign_contact"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    salesforce_contact_id: Mapped[str] = mapped_column(String(30), index=True)
    salesforce_account_id: Mapped[str | None] = mapped_column(String(30), nullable=True)
    salesforce_campaign_member_id: Mapped[str | None] = mapped_column(String(30), nullable=True)
    first_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(80), nullable=True)
    mobile_phone: Mapped[str | None] = mapped_column(String(80), nullable=True)
    account_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    account_industry: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="SELECTED")
    email_status: Mapped[str] = mapped_column(String(30), default="NOT_SENT", index=True)
    email_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    call_status: Mapped[str] = mapped_column(String(30), default="NOT_STARTED", index=True)
    call_attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    call_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)
    campaign: Mapped[Campaign] = relationship(back_populates="contacts")

class CampaignCadence(Base):
    __tablename__ = "campaign_cadences"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", index=True)
    frequency: Mapped[str] = mapped_column(String(10))
    interval: Mapped[int] = mapped_column(Integer, default=1)
    days_of_week: Mapped[list] = mapped_column(JSON, default=list)
    send_time: Mapped[str] = mapped_column(String(5))
    time_zone: Mapped[str] = mapped_column(String(100))
    start_date: Mapped[str] = mapped_column(String(10))
    max_runs: Mapped[int] = mapped_column(Integer, default=1)
    run_count: Mapped[int] = mapped_column(Integer, default=0)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_run_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    last_run_summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    last_run_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    email_config: Mapped[dict] = mapped_column(JSON, default=dict)
    lease_owner: Mapped[str | None] = mapped_column(String(120), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)
    campaign: Mapped[Campaign] = relationship(back_populates="cadence")

class CampaignRun(Base):
    __tablename__ = "campaign_runs"
    __table_args__ = (UniqueConstraint("cadence_id", "run_number", name="uq_cadence_run_number"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    cadence_id: Mapped[str | None] = mapped_column(ForeignKey("campaign_cadences.id", ondelete="SET NULL"), nullable=True, index=True)
    run_number: Mapped[int] = mapped_column(Integer, default=0)
    trigger: Mapped[str] = mapped_column(String(20), default="MANUAL")
    status: Mapped[str] = mapped_column(String(20), default="RUNNING", index=True)
    attempted_count: Mapped[int] = mapped_column(Integer, default=0)
    accepted_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, default=0)
    unknown_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    campaign: Mapped[Campaign] = relationship(back_populates="runs")

class CampaignAudit(Base):
    __tablename__ = "campaign_audit"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[str | None] = mapped_column(ForeignKey("campaigns.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, index=True)
    campaign: Mapped[Campaign | None] = relationship(back_populates="audit_events")

class ActivityEvent(Base):
    __tablename__ = "activity_events"
    __table_args__ = (UniqueConstraint("provider", "external_id", name="uq_provider_external_event"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    campaign_id: Mapped[str | None] = mapped_column(ForeignKey("campaigns.id", ondelete="SET NULL"), nullable=True, index=True)
    provider: Mapped[str] = mapped_column(String(30), index=True)
    external_id: Mapped[str] = mapped_column(String(255))
    contact_email: Mapped[str | None] = mapped_column(String(320), nullable=True, index=True)
    salesforce_contact_id: Mapped[str | None] = mapped_column(String(30), nullable=True, index=True)
    event_type: Mapped[str] = mapped_column(String(80), index=True)
    event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    sync_status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)
    salesforce_task_id: Mapped[str | None] = mapped_column(String(30), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    campaign: Mapped[Campaign | None] = relationship(back_populates="activities")

class EmailSendLog(Base):
    __tablename__ = "email_send_logs"
    __table_args__ = (
        UniqueConstraint("attempt_key", name="uq_email_send_attempt_key"),
        Index("ix_email_send_daily_cap", "user_id", "local_date", "status"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    attempt_key: Mapped[str] = mapped_column(String(80), unique=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    campaign_run_id: Mapped[str | None] = mapped_column(ForeignKey("campaign_runs.id", ondelete="SET NULL"), nullable=True, index=True)
    salesforce_contact_id: Mapped[str] = mapped_column(String(30), index=True)
    local_date: Mapped[str] = mapped_column(String(10), index=True)
    timezone: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(30), index=True)
    provider_message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)

class UserDailySendQuota(Base):
    __tablename__ = "user_daily_send_quotas"
    __table_args__ = (UniqueConstraint("user_id", "local_date", name="uq_user_daily_send_quota"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    local_date: Mapped[str] = mapped_column(String(10), index=True)
    timezone: Mapped[str] = mapped_column(String(80))
    used_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)
