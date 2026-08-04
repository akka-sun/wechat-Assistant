from insightflow.feedback.models import FeedbackSignal, PreferenceProfile, ProfileCandidate


def _clamp(value: float) -> float:
    return round(min(1.0, max(0.0, value)), 2)


class PreferenceLearner:
    def propose(
        self, profile: PreferenceProfile, feedback: FeedbackSignal
    ) -> ProfileCandidate | None:
        if feedback.kind == "deep_dive":
            return None
        topics = dict(profile.topics)
        sources = dict(profile.sources)
        if feedback.kind in {"useful", "irrelevant"}:
            assert feedback.topic is not None
            delta = 0.10 if feedback.kind == "useful" else -0.10
            topics[feedback.topic] = _clamp(topics.get(feedback.topic, 0.5) + delta)
        else:
            assert feedback.source is not None
            sources[feedback.source] = _clamp(sources.get(feedback.source, 0.5) - 0.15)
        return ProfileCandidate(
            user_id=profile.user_id,
            base_version=profile.version,
            topics=topics,
            sources=sources,
            evidence_ids=[str(feedback.id)],
        )
