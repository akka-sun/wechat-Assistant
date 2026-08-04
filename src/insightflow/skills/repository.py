from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insightflow.db.tables import RuntimeEventRow, SkillRow, SkillVersionRow
from insightflow.skills.models import SkillDocument, StoredSkill
from insightflow.skills.parser import InvalidSkill, parse_skill
from insightflow.tools.models import SkillRecord


class SkillRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_candidate(
        self,
        document: SkillDocument,
        *,
        proposal_action: str,
        proposal_hash: str,
        proposal_reason: str,
    ) -> StoredSkill:
        if not proposal_hash or not proposal_reason:
            raise ValueError("governed candidates require proposal hash and reason")
        return await self._persist_candidate(
            document,
            proposal_action=proposal_action,
            proposal_hash=proposal_hash,
            proposal_reason=proposal_reason,
        )

    async def create_bootstrap_candidate(self, document: SkillDocument) -> StoredSkill:
        """Import a trusted seed skill; bootstrap versions are not lifecycle-approvable."""
        return await self._persist_candidate(document)

    async def _persist_candidate(
        self,
        document: SkillDocument,
        *,
        proposal_action: str | None = None,
        proposal_hash: str | None = None,
        proposal_reason: str | None = None,
    ) -> StoredSkill:
        document = parse_skill(document.to_markdown())
        await self._session.execute(
            select(func.pg_advisory_xact_lock(func.hashtext(document.name)))
        )
        existing = (
            await self._session.execute(select(SkillRow).where(SkillRow.name == document.name))
        ).scalar_one_or_none()
        if proposal_action == "create" and existing is not None:
            raise ValueError("create proposal requires a new skill name")
        if proposal_action == "patch" and existing is None:
            raise ValueError("patch proposal requires an existing skill")
        if proposal_action not in {None, "create", "patch"}:
            raise ValueError("invalid proposal action")
        if existing is None:
            row = SkillRow(
                name=document.name, status="candidate", active_version=None, rejected_hashes=[]
            )
            self._session.add(row)
            await self._session.flush()
            version = 1
        else:
            row = existing
            latest = (
                await self._session.execute(
                    select(SkillVersionRow.version)
                    .where(SkillVersionRow.skill_id == row.id)
                    .order_by(SkillVersionRow.version.desc())
                    .limit(1)
                )
            ).scalar_one()
            version = latest + 1
        self._session.add(SkillVersionRow(
            skill_id=row.id, version=version, description=document.description,
            triggers=document.triggers, required_tools=document.required_tools,
            document=document.to_markdown(), status="candidate",
            proposal_action=proposal_action, proposal_hash=proposal_hash,
            proposal_reason=proposal_reason,
        ))
        await self._session.commit()
        return StoredSkill(id=row.id, name=row.name, status="candidate", version=version)

    async def is_rejected_hash(self, name: str, proposal_hash: str) -> bool:
        rejected_hashes = (
            await self._session.execute(
                select(SkillRow.rejected_hashes).where(SkillRow.name == name)
            )
        ).scalar_one_or_none()
        return rejected_hashes is not None and proposal_hash in rejected_hashes

    async def list_active(self) -> list[SkillRecord]:
        result = await self._session.execute(
            select(SkillRow, SkillVersionRow)
            .join(
                SkillVersionRow,
                (SkillVersionRow.skill_id == SkillRow.id)
                & (SkillVersionRow.version == SkillRow.active_version),
            )
            .where(SkillRow.status == "active", SkillVersionRow.status == "active")
            .order_by(SkillRow.name)
        )
        return [
            SkillRecord(
                name=row.name, description=version.description, status="active",
                version=version.version, triggers=list(version.triggers), document=None,
            )
            for row, version in result.all()
        ]

    async def load_active(self, name: str) -> SkillRecord | None:
        result = await self._session.execute(
            select(SkillRow, SkillVersionRow)
            .join(
                SkillVersionRow,
                (SkillVersionRow.skill_id == SkillRow.id)
                & (SkillVersionRow.version == SkillRow.active_version),
            )
            .where(
                SkillRow.name == name, SkillRow.status == "active",
                SkillVersionRow.status == "active",
            )
        )
        pair = result.one_or_none()
        if pair is None:
            return None
        row, version = pair
        try:
            validated = parse_skill(version.document)
        except InvalidSkill:
            return None
        return SkillRecord(
            name=row.name, description=version.description, status="active",
            version=version.version, triggers=list(version.triggers),
            document=validated.to_markdown(),
        )

    async def record_loaded(self, trace_id: str, skill: SkillRecord) -> None:
        self._session.add(RuntimeEventRow(
            trace_id=trace_id, event_type="skill_loaded", step=None,
            payload={"name": skill.name, "version": skill.version},
        ))
        await self._session.commit()
