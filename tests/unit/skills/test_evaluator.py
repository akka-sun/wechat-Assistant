from insightflow.skills.evaluator import ReplayLimits, ReplayMetrics, SkillEvaluator


def test_replay_gate_requires_improvement_without_guardrail_regression() -> None:
    baseline = ReplayMetrics(
        task_success=0.70, relevance=0.70, groundedness=0.90, duplicate_rate=0.10,
        critical_recall=0.90, latency_ms=1000, cost_usd=0.10,
    )
    candidate = ReplayMetrics(
        task_success=0.80, relevance=0.72, groundedness=0.89, duplicate_rate=0.11,
        critical_recall=0.89, latency_ms=1100, cost_usd=0.11,
    )

    decision = SkillEvaluator(ReplayLimits()).compare(candidate, baseline, cases=20)

    assert decision.passed is True
    assert decision.improvement["task_success"] == 0.1


def test_replay_gate_rejects_groundedness_regression_despite_success_gain() -> None:
    baseline = ReplayMetrics(
        task_success=0.70, relevance=0.70, groundedness=0.90, duplicate_rate=0.10,
        critical_recall=0.90, latency_ms=1000, cost_usd=0.10,
    )
    candidate = baseline.model_copy(update={"task_success": 0.90, "groundedness": 0.75})

    decision = SkillEvaluator(ReplayLimits()).compare(candidate, baseline, cases=20)

    assert decision.passed is False
    assert "groundedness" in decision.failed_guardrails
