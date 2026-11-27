from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Repo(Base):
    __tablename__ = "repos"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    github_id: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False)
    owner: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    snapshots: Mapped[list["Snapshot"]] = relationship(
        back_populates="repo",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        Index("uq_repos_owner_name_lower", func.lower(owner), func.lower(name), unique=True),
    )


class Snapshot(Base):
    __tablename__ = "snapshots"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    repo_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("repos.id", ondelete="CASCADE"), nullable=False
    )
    taken_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    stars: Mapped[int] = mapped_column(Integer, nullable=False)
    forks: Mapped[int] = mapped_column(Integer, nullable=False)
    # Stored issues-only (GitHub open_issues_count minus open_prs).
    open_issues: Mapped[int] = mapped_column(Integer, nullable=False)
    open_prs: Mapped[int] = mapped_column(Integer, nullable=False)
    last_push_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    repo: Mapped["Repo"] = relationship(back_populates="snapshots")

    __table_args__ = (
        CheckConstraint("stars >= 0", name="ck_snapshots_stars_nonneg"),
        CheckConstraint("forks >= 0", name="ck_snapshots_forks_nonneg"),
        CheckConstraint("open_issues >= 0", name="ck_snapshots_open_issues_nonneg"),
        CheckConstraint("open_prs >= 0", name="ck_snapshots_open_prs_nonneg"),
        Index("ix_snapshots_repo_taken", "repo_id", taken_at.desc()),
    )


class SyncRun(Base):
    __tablename__ = "sync_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    repos_ok: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    repos_failed: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
