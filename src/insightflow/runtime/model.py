from typing import Protocol

from insightflow.runtime.messages import Message, ModelResponse
from insightflow.runtime.tools import ToolDefinition


class ModelPort(Protocol):
    async def complete(
        self,
        messages: list[Message],
        tools: list[ToolDefinition],
        timeout_seconds: float,
    ) -> ModelResponse: ...
