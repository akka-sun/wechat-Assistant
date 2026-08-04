from insightflow.skills.repository import SkillRepository
from insightflow.tools.models import SkillRecord


class SkillNotFound(LookupError):
    pass


class SkillCatalog:
    def __init__(self, repository: SkillRepository, trace_id: str) -> None:
        self._repository = repository
        self._trace_id = trace_id

    async def list_active(self) -> list[SkillRecord]:
        return await self._repository.list_active()

    async def load(self, name: str) -> SkillRecord:
        skill = await self._repository.load_active(name)
        if skill is None:
            raise SkillNotFound("skill not found")
        await self._repository.record_loaded(self._trace_id, skill)
        return skill

    async def list_skills(self) -> list[SkillRecord]:
        return await self.list_active()

    async def load_skill(self, name: str) -> SkillRecord:
        return await self.load(name)
