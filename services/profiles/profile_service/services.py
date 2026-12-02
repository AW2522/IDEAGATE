"""Services: business rules. They use repositories and raise domain errors, never HTTP."""

from __future__ import annotations

from sqlalchemy.orm import Session

from ideagate_common.schemas import StudentProfile, Verdict

from . import security
from .api_models import IdeaIn, IdeaOut, IdeaVersionOut, ProfileOut, TokenOut
from .models import (
    DimensionScoreRecord,
    Idea,
    IdeaVersion,
    Profile,
    User,
    VerdictRecord,
    utc_now,
)
from .repositories import IdeaRepository, ProfileRepository, UserRepository, VerdictRepository
from .settings import Settings


class DomainError(Exception):
    """Base class; routes translate these into HTTP status codes."""


class NotFound(DomainError):
    pass


class Conflict(DomainError):
    pass


class InvalidCredentials(DomainError):
    pass


class AuthService:
    def __init__(self, session: Session, settings: Settings) -> None:
        self.session = session
        self.users = UserRepository(session)
        self.settings = settings

    def register(self, email: str, password: str) -> str:
        if self.users.by_email(email):
            raise Conflict("an account with this email already exists")
        user = self.users.add(email, security.hash_password(password))
        self.session.commit()
        return user.id

    def login(self, email: str, password: str) -> TokenOut:
        user = self.users.by_email(email)
        # Same error for unknown email and wrong password: do not reveal which.
        if user is None or not security.verify_password(password, user.password_hash):
            raise InvalidCredentials("email or password is wrong")
        token = security.create_token(
            user.id, self.settings.jwt_secret, self.settings.jwt_ttl_minutes
        )
        return TokenOut(access_token=token, user_id=user.id)


def require_user(session: Session, user_id: str) -> None:
    if session.get(User, user_id) is None:
        raise NotFound("user not found")


class ProfileService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.profiles = ProfileRepository(session)

    def get(self, user_id: str) -> ProfileOut:
        row = self.profiles.get(user_id)
        if row is None:
            raise NotFound("no profile yet")
        return self._out(row)

    def save(self, profile: StudentProfile) -> ProfileOut:
        """Create or update. The version only goes up when something actually changed,
        so unchanged saves do not invalidate cached verdicts."""
        require_user(self.session, profile.user_id)
        data = profile.model_dump(mode="json")
        row = self.profiles.get(profile.user_id)
        if row is None:
            row = self.profiles.add(Profile(user_id=profile.user_id, data=data, version=1))
        elif row.data != data:
            row.data = data
            row.version += 1
            row.updated_at = utc_now()
        self.session.commit()
        return self._out(row)

    @staticmethod
    def _out(row: Profile) -> ProfileOut:
        return ProfileOut(
            profile=StudentProfile.model_validate(row.data),
            version=row.version,
            updated_at=row.updated_at,
        )


class IdeaService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.ideas = IdeaRepository(session)
        self.verdicts = VerdictRepository(session)

    def create(self, data: IdeaIn) -> IdeaOut:
        require_user(self.session, data.user_id)
        idea = self.ideas.add(Idea(user_id=data.user_id, title=data.title, source=data.source))
        self.ideas.add_version(idea.id, 1, data.text)
        self.session.commit()
        return self._out(idea, 1)

    def list_for_user(self, user_id: str) -> list[IdeaOut]:
        return [
            self._out(i, self.ideas.latest_version_number(i.id))
            for i in self.ideas.list_for_user(user_id)
        ]

    def add_version(self, idea_id: str, user_id: str, text: str) -> IdeaVersionOut:
        self._owned(idea_id, user_id)
        number = self.ideas.latest_version_number(idea_id) + 1
        row = self.ideas.add_version(idea_id, number, text)
        self.session.commit()
        return self._version_out(row)

    def versions(self, idea_id: str, user_id: str) -> list[IdeaVersionOut]:
        self._owned(idea_id, user_id)
        return [self._version_out(v) for v in self.ideas.versions(idea_id)]

    def save_verdict(self, verdict: Verdict) -> str:
        version = self.ideas.version(verdict.idea_id, verdict.version)
        if version is None:
            raise NotFound(f"idea {verdict.idea_id} has no version {verdict.version}")
        record = VerdictRecord(
            idea_version_id=version.id,
            run_id=verdict.run_id,
            verdict=verdict.verdict.value,
            stability=verdict.stability.value,
            score=verdict.score,
            confidence=verdict.confidence,
            payload=verdict.model_dump(mode="json"),
        )
        dims = [
            DimensionScoreRecord(
                dimension=s.dimension.value,
                score=s.score,
                confidence=s.confidence,
                evidence_ids=list(s.evidence_ids),
            )
            for s in verdict.scores
        ]
        self.verdicts.add(record, dims)
        self.session.commit()
        return record.id

    def verdict(self, idea_id: str, version: int, user_id: str) -> Verdict:
        self._owned(idea_id, user_id)
        row = self.ideas.version(idea_id, version)
        record = self.verdicts.latest_for_version(row.id) if row else None
        if record is None:
            raise NotFound("no verdict for this version yet")
        return Verdict.model_validate(record.payload)

    def _owned(self, idea_id: str, user_id: str) -> Idea:
        idea = self.ideas.get(idea_id)
        # Someone else's idea looks exactly like a missing one: do not leak that it exists.
        if idea is None or idea.user_id != user_id:
            raise NotFound("idea not found")
        return idea

    def _version_out(self, row: IdeaVersion) -> IdeaVersionOut:
        record = self.verdicts.latest_for_version(row.id)
        return IdeaVersionOut(
            idea_id=row.idea_id,
            version=row.version,
            text=row.text,
            created_at=row.created_at,
            verdict=record.verdict if record else None,
            score=record.score if record else None,
        )

    @staticmethod
    def _out(idea: Idea, latest: int) -> IdeaOut:
        return IdeaOut(
            id=idea.id,
            user_id=idea.user_id,
            title=idea.title,
            source=idea.source,
            latest_version=latest,
            created_at=idea.created_at,
        )
