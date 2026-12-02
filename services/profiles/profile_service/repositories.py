"""Repositories: the only layer that talks SQL. No business rules here."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import DimensionScoreRecord, Idea, IdeaVersion, Profile, User, VerdictRecord


class UserRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def by_email(self, email: str) -> User | None:
        return self.session.scalar(select(User).where(User.email == email))

    def add(self, email: str, password_hash: str) -> User:
        user = User(email=email, password_hash=password_hash)
        self.session.add(user)
        self.session.flush()
        return user


class ProfileRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, user_id: str) -> Profile | None:
        return self.session.get(Profile, user_id)

    def add(self, profile: Profile) -> Profile:
        self.session.add(profile)
        self.session.flush()
        return profile


class IdeaRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, idea_id: str) -> Idea | None:
        return self.session.get(Idea, idea_id)

    def list_for_user(self, user_id: str) -> Sequence[Idea]:
        stmt = select(Idea).where(Idea.user_id == user_id).order_by(Idea.created_at.desc())
        return self.session.scalars(stmt).all()

    def add(self, idea: Idea) -> Idea:
        self.session.add(idea)
        self.session.flush()
        return idea

    def latest_version_number(self, idea_id: str) -> int:
        stmt = select(func.max(IdeaVersion.version)).where(IdeaVersion.idea_id == idea_id)
        return self.session.scalar(stmt) or 0

    def add_version(self, idea_id: str, version: int, text: str) -> IdeaVersion:
        row = IdeaVersion(idea_id=idea_id, version=version, text=text)
        self.session.add(row)
        self.session.flush()
        return row

    def versions(self, idea_id: str) -> Sequence[IdeaVersion]:
        stmt = (
            select(IdeaVersion).where(IdeaVersion.idea_id == idea_id).order_by(IdeaVersion.version)
        )
        return self.session.scalars(stmt).all()

    def version(self, idea_id: str, version: int) -> IdeaVersion | None:
        stmt = select(IdeaVersion).where(
            IdeaVersion.idea_id == idea_id, IdeaVersion.version == version
        )
        return self.session.scalar(stmt)


class VerdictRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, record: VerdictRecord, dimensions: list[DimensionScoreRecord]) -> VerdictRecord:
        self.session.add(record)
        self.session.flush()
        for d in dimensions:
            d.verdict_id = record.id
            self.session.add(d)
        self.session.flush()
        return record

    def latest_for_version(self, idea_version_id: str) -> VerdictRecord | None:
        stmt = (
            select(VerdictRecord)
            .where(VerdictRecord.idea_version_id == idea_version_id)
            .order_by(VerdictRecord.created_at.desc(), VerdictRecord.id.desc())
            .limit(1)
        )
        return self.session.scalar(stmt)
