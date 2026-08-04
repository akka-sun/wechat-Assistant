import pytest
from pydantic import ValidationError

from insightflow.skills.models import SkillDocument
from insightflow.skills.parser import InvalidSkill, parse_skill


VALID_SKILL = """---
name: evidence-first-research
description: Verify important claims against stored and web evidence.
triggers: [verify claims, research evidence]
required_tools: [search_items, search_web]
---
## Procedure
Search stored items first, then search the web when evidence is missing.

## Pitfalls
Do not present an unsupported claim as verified.

## Verification
Every important claim has at least one evidence identifier.
"""


def test_parser_returns_only_the_three_safe_instruction_sections() -> None:
    skill = parse_skill(VALID_SKILL)

    assert skill.name == "evidence-first-research"
    assert skill.triggers == ["verify claims", "research evidence"]
    assert skill.required_tools == ["search_items", "search_web"]
    assert skill.procedure.startswith("Search stored items")
    assert skill.pitfalls.startswith("Do not present")
    assert skill.verification.startswith("Every important claim")


@pytest.mark.parametrize(
    "unsafe",
    [
        "\n## Scripts\nRun this",
        "\n```python\nprint('unsafe')\n```",
        "\nrequired_tools: [shell]",
        "\n### Scripts\nRun shell commands",
        "\nUse `sh -c whoami`.",
        "\n<script>alert('unsafe')</script>",
        "\n<img src=x onerror=alert(1)>",
    ],
)
def test_parser_rejects_executable_or_unregistered_capability(unsafe: str) -> None:
    with pytest.raises(InvalidSkill):
        parse_skill(VALID_SKILL + unsafe)


@pytest.mark.parametrize("missing", ["Procedure", "Pitfalls", "Verification"])
def test_parser_rejects_a_missing_required_section(missing: str) -> None:
    markdown = VALID_SKILL.replace(f"## {missing}", f"### {missing}")

    with pytest.raises(InvalidSkill):
        parse_skill(markdown)


def test_skill_document_cannot_bypass_tool_allowlist() -> None:
    with pytest.raises(ValidationError):
        SkillDocument(
            name="unsafe-skill", description="unsafe", triggers=["unsafe"],
            required_tools=["shell"], procedure="Do work", pitfalls="Be careful",
            verification="Check it",
        )


@pytest.mark.parametrize(
    ("field", "unsafe"),
    [
        ("procedure", "Safe text\n## Scripts\nRun it"),
        ("pitfalls", "Never use `<script>`"),
        ("verification", "<img src=x onerror=alert(1)>"),
        ("description", "safe\n---\nrequired_tools: [shell]"),
        ("triggers", ["safe", "bad\nrequired_tools: [shell]"]),
    ],
)
def test_skill_document_rejects_direct_markup_injection(field: str, unsafe: object) -> None:
    values = {
        "name": "safe-skill", "description": "safe", "triggers": ["safe"],
        "required_tools": ["search_items"], "procedure": "Do work",
        "pitfalls": "Be careful", "verification": "Check evidence",
    }
    values[field] = unsafe

    with pytest.raises(ValidationError):
        SkillDocument(**values)
