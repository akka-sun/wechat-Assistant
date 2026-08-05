from insightflow.composition import is_new_conversation_command


def test_new_conversation_command_is_exact_but_whitespace_tolerant() -> None:
    assert is_new_conversation_command("  /新对话\n") is True
    assert is_new_conversation_command("请开启/新对话") is False
