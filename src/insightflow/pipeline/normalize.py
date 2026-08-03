import hashlib
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TRACKING_KEYS = {"spm", "ref"}


def normalize_url(url: str) -> str:
    """Return a stable URL without fragments or known tracking parameters."""

    parsed = urlsplit(url.strip())
    scheme = parsed.scheme.lower()
    hostname = (parsed.hostname or "").lower()
    port = parsed.port
    if port and not ((scheme == "https" and port == 443) or (scheme == "http" and port == 80)):
        hostname = f"{hostname}:{port}"

    path = parsed.path or "/"
    if path != "/":
        path = path.rstrip("/")

    query_items = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in TRACKING_KEYS
    ]
    query = urlencode(sorted(query_items))
    return urlunsplit((scheme, hostname, path, query, ""))


def content_fingerprint(title: str, body: str) -> str:
    """Hash case- and whitespace-normalized content for exact duplicate detection."""

    normalized = "\n".join((" ".join(title.lower().split()), " ".join(body.lower().split())))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

