from collections import deque

from insightflow.runtime.messages import Message, ModelResponse
from insightflow.runtime.model import ModelPort
from insightflow.runtime.tools import ToolDefinition


class FakeModel(ModelPort):
    def __init__(self, responses: list[ModelResponse]) -> None:
        self._responses = deque(responses)
        self.requests: list[tuple[list[Message], list[ToolDefinition], float]] = []

    async def complete(
        self,
        messages: list[Message],
        tools: list[ToolDefinition],
        timeout_seconds: float,
    ) -> ModelResponse:
        self.requests.append((messages, tools, timeout_seconds))
        return self._responses.popleft()
