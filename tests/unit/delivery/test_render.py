from uuid import UUID

import pytest

from insightflow.delivery.render import (
    AlertMessage,
    DigestMessage,
    SkillCandidateMessage,
    render_alert,
    render_digest,
    render_skill_candidate,
)
from insightflow.delivery.wecom import parse_callback_command


def test_digest_and_alert_render_distinct_evidence_bound_templates() -> None:
    digest = render_digest(DigestMessage(
        title="Agent updates", summary="Two verified updates.",
        claims=["[ev-1] Framework released v2"],
    ))
    alert = render_alert(AlertMessage(
        title="Critical release", summary="Security patch available.",
        evidence_ids=["ev-official-1"],
    ))

    assert "信息摘要" in digest["markdown"]["content"]
    assert "[ev-1]" in digest["markdown"]["content"]
    assert "重要提醒" in alert["markdown"]["content"]
    assert "ev-official-1" in alert["markdown"]["content"]


def test_skill_candidate_includes_audit_data_and_exact_commands() -> None:
    candidate_id = UUID("00000000-0000-0000-0000-000000000123")

    payload = render_skill_candidate(SkillCandidateMessage(
        candidate_id=candidate_id,
        name="evidence-first-research",
        reason="Repeated successful workflow",
        evidence_run_ids=["run-1", "run-2"],
        replay_delta={"task_success": 0.12, "groundedness": 0.01},
    ))
    content = payload["markdown"]["content"]

    assert "evidence-first-research" in content
    assert "run-1, run-2" in content
    assert "task_success: +0.120" in content
    assert f"批准技能 {candidate_id}" in content
    assert f"拒绝技能 {candidate_id}" in content


def test_long_skill_message_reserves_space_for_both_approval_commands() -> None:
    candidate_id = UUID("00000000-0000-0000-0000-000000000123")
    payload = render_skill_candidate(SkillCandidateMessage(
        candidate_id=candidate_id, name="long-skill", reason="r" * 2000,
        evidence_run_ids=[f"run-{index}" for index in range(100)],
        replay_delta={f"metric-{index}": 0.1 for index in range(100)},
    ))
    content = payload["markdown"]["content"]

    assert len(content) <= 4096
    assert content.endswith(f"批准技能 {candidate_id}\n\n拒绝技能 {candidate_id}")
    lines = content.splitlines()
    assert f"批准技能 {candidate_id}" in lines
    assert f"拒绝技能 {candidate_id}" in lines


def test_callback_parser_accepts_only_exact_feedback_and_skill_commands() -> None:
    digest_id = "00000000-0000-0000-0000-000000000011"
    candidate_id = "00000000-0000-0000-0000-000000000123"

    assert parse_callback_command(f"有用 {digest_id} agent-memory").kind == "useful"
    assert parse_callback_command(f"不相关 {digest_id} agent-memory").kind == "irrelevant"
    assert parse_callback_command(f"减少来源 {digest_id} marketing-blog").kind == "less_from_source"
    assert parse_callback_command(f"深入研究 {digest_id}").kind == "deep_dive"
    assert parse_callback_command(f"批准技能 {candidate_id}").action == "approve"
    assert parse_callback_command(f"拒绝技能 {candidate_id}").action == "reject"


@pytest.mark.parametrize(
    "unsafe",
    [
        "深入研究 ------------------------------------",
        f"有用 00000000-0000-0000-0000-000000000011 {'x' * 257}",
    ],
)
def test_callback_parser_rejects_malformed_uuid_and_oversized_target(unsafe: str) -> None:
    with pytest.raises(ValueError):
        parse_callback_command(unsafe)
