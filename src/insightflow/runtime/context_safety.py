import json
from typing import Any

FORBIDDEN_CONTEXT_FIELDS = {
    "authorization",
    "api_key",
    "webhook",
    "headers",
    "raw_headers",
    "cookie",
    "set-cookie",
}


def sanitize_context_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[REDACTED]"
            if key.lower() in FORBIDDEN_CONTEXT_FIELDS
            else sanitize_context_value(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [sanitize_context_value(item) for item in value]
    return value


def strip_forbidden_context_fields(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: strip_forbidden_context_fields(item)
            for key, item in value.items()
            if key.lower() not in FORBIDDEN_CONTEXT_FIELDS
        }
    if isinstance(value, list):
        return [strip_forbidden_context_fields(item) for item in value]
    return value


def sanitize_serialized_content(content: str) -> str:
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        return content
    return json.dumps(sanitize_context_value(parsed), ensure_ascii=False, sort_keys=True)
