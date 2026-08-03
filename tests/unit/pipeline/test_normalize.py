from insightflow.pipeline.normalize import content_fingerprint, normalize_url


def test_normalize_url_drops_tracking_fragment_and_default_port() -> None:
    value = normalize_url(
        "HTTPS://EXAMPLE.com:443/a/?utm_source=rss&b=2&spm=abc#top"
    )

    assert value == "https://example.com/a?b=2"


def test_normalize_url_sorts_query_parameters() -> None:
    first = normalize_url("https://example.com/article?z=3&a=1")
    second = normalize_url("https://example.com/article?a=1&z=3")

    assert first == second == "https://example.com/article?a=1&z=3"


def test_content_fingerprint_ignores_case_and_whitespace() -> None:
    first = content_fingerprint("Agent Memory", "A practical\n  guide")
    second = content_fingerprint(" agent memory ", "a PRACTICAL guide")

    assert first == second
    assert len(first) == 64

