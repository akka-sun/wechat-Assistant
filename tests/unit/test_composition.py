from insightflow.composition import is_explicit_preference, render_agent_result
from insightflow.domain.models import AgentResult, Claim


def test_explicit_preference_detection_is_conservative() -> None:
    assert is_explicit_preference("以后报告先给结论，再给证据") is True
    assert is_explicit_preference("研究一下这家公司") is False


def test_agent_result_is_rendered_for_chat() -> None:
    result = AgentResult(
        title="结论", summary="值得申请",
        claims=[Claim(text="岗位仍开放", confidence=0.9, verified=True, evidence_ids=["e1"])],
        output_type="digest",
    )

    rendered = render_agent_result(result)

    assert rendered.startswith("## 结论")
    assert "岗位仍开放" in rendered
