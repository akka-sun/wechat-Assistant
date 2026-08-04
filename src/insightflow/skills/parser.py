import re

from pydantic import ValidationError

from insightflow.skills.models import ALLOWED_SKILL_TOOLS, SkillDocument

METADATA_KEYS = {"name", "description", "triggers", "required_tools"}
SECTION_NAMES = ("Procedure", "Pitfalls", "Verification")


class InvalidSkill(ValueError):
    pass


def _parse_list(raw: str) -> list[str]:
    if not (raw.startswith("[") and raw.endswith("]")):
        raise InvalidSkill("list metadata must use [item, item] syntax")
    values = [item.strip() for item in raw[1:-1].split(",") if item.strip()]
    if not values:
        raise InvalidSkill("list metadata must not be empty")
    return values


def _parse_frontmatter(raw: str) -> dict[str, str]:
    metadata: dict[str, str] = {}
    for line in raw.splitlines():
        if ":" not in line:
            raise InvalidSkill("frontmatter entries must be key-value pairs")
        key, value = (part.strip() for part in line.split(":", 1))
        if key not in METADATA_KEYS or key in metadata or not value:
            raise InvalidSkill("frontmatter contains an unknown, duplicate, or empty field")
        metadata[key] = value
    if set(metadata) != METADATA_KEYS:
        raise InvalidSkill("frontmatter is missing required fields")
    return metadata


def parse_skill(markdown: str) -> SkillDocument:
    if "`" in markdown or "<" in markdown or ">" in markdown:
        raise InvalidSkill("code and HTML markup are not allowed")
    parts = markdown.strip().split("---")
    if len(parts) != 3 or parts[0].strip():
        raise InvalidSkill("skill requires one YAML-like frontmatter block")
    metadata = _parse_frontmatter(parts[1].strip())
    body = parts[2].strip()
    if re.search(r"(?m)^(?:name|description|triggers|required_tools)\s*:", body):
        raise InvalidSkill("metadata fields are allowed only in frontmatter")
    headings = re.findall(r"(?m)^(#{1,6})\s+(.+?)\s*$", body)
    if headings != [("##", name) for name in SECTION_NAMES]:
        raise InvalidSkill("skill body must contain exactly Procedure, Pitfalls, Verification")
    match = re.fullmatch(
        r"## Procedure\s*\n(?P<procedure>.*?)\n+## Pitfalls\s*\n"
        r"(?P<pitfalls>.*?)\n+## Verification\s*\n(?P<verification>.*)",
        body,
        flags=re.DOTALL,
    )
    if match is None:
        raise InvalidSkill("skill sections are malformed")
    required_tools = _parse_list(metadata["required_tools"])
    if not set(required_tools) <= ALLOWED_SKILL_TOOLS:
        raise InvalidSkill("skill requests an unregistered tool")
    try:
        return SkillDocument(
            name=metadata["name"],
            description=metadata["description"],
            triggers=_parse_list(metadata["triggers"]),
            required_tools=required_tools,
            **{key: value.strip() for key, value in match.groupdict().items()},
        )
    except ValidationError as exc:
        raise InvalidSkill("skill metadata or sections are invalid") from exc
