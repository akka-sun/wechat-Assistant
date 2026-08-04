from uuid import UUID

from pydantic import BaseModel, Field

WeComPayload = dict[str, object]


def _safe(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _safe_inline(value: str) -> str:
    return " ".join(_safe(value).splitlines())


def _fit_utf8(content: str, limit: int) -> str:
    encoded = content.encode("utf-8")
    if len(encoded) <= limit:
        return content
    return encoded[:limit].decode("utf-8", errors="ignore")


def _payload(content: str) -> WeComPayload:
    return {"msgtype": "markdown", "markdown": {"content": _fit_utf8(content, 4096)}}


class DigestMessage(BaseModel):
    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    claims: list[str] = Field(default_factory=list)


class AlertMessage(BaseModel):
    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)


class SkillCandidateMessage(BaseModel):
    candidate_id: UUID
    name: str
    reason: str
    evidence_run_ids: list[str]
    replay_delta: dict[str, float]


def render_digest(message: DigestMessage) -> WeComPayload:
    claims = "\n".join(f"> {_safe(claim)}" for claim in message.claims) or "> 暂无结论"
    return _payload(
        f"## 信息摘要｜{_safe(message.title)}\n{_safe(message.summary)}\n\n{claims}"
    )


def render_alert(message: AlertMessage) -> WeComPayload:
    evidence = ", ".join(_safe(item) for item in message.evidence_ids)
    return _payload(
        f"## <font color=\"warning\">重要提醒</font>｜{_safe(message.title)}\n"
        f"{_safe(message.summary)}\n\n证据：{evidence}"
    )


def render_skill_candidate(message: SkillCandidateMessage) -> WeComPayload:
    runs = ", ".join(_safe_inline(item) for item in message.evidence_run_ids) or "无"
    deltas = "\n".join(
        f"> {_safe_inline(name)}: {value:+.3f}"
        for name, value in sorted(message.replay_delta.items())
    )
    suffix = (
        f"\n\n批准技能 {message.candidate_id}\n\n"
        f"拒绝技能 {message.candidate_id}"
    )
    prefix = (
        f"## 待审批 Skill｜{_safe_inline(message.name)}\n"
        f"原因：{_safe_inline(message.reason)}\n\n证据运行：{runs}\n\n回放变化：\n{deltas}\n\n"
    )
    prefix_budget = 4096 - len(suffix.encode("utf-8"))
    return _payload(_fit_utf8(prefix, prefix_budget) + suffix)
