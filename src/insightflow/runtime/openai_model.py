import json
from typing import Any

import httpx

from insightflow.runtime.errors import (
    ModelAuthenticationError,
    ModelProviderError,
    ModelRateLimitError,
    ModelResponseError,
    ModelTimeoutError,
)
from insightflow.runtime.messages import Message, ModelResponse, Role, ToolCall, Usage
from insightflow.runtime.tools import ToolDefinition


class OpenAICompatibleModel:
    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        base_url: str,
        api_key: str,
        model_name: str,
    ) -> None:
        self._client = client
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model_name = model_name

    async def complete(
        self,
        messages: list[Message],
        tools: list[ToolDefinition],
        timeout_seconds: float,
    ) -> ModelResponse:
        try:
            response = await self._client.post(
                f"{self._base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={
                    "model": self._model_name,
                    "messages": [self._serialize_message(message) for message in messages],
                    "tools": [self._serialize_tool(tool) for tool in tools],
                },
                timeout=timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise ModelTimeoutError("Model request timed out") from exc

        if response.status_code == 401:
            raise ModelAuthenticationError("Model authentication failed")
        if response.status_code == 429:
            raise ModelRateLimitError("Model rate limit exceeded")
        if response.is_error:
            raise ModelProviderError("Model provider request failed")

        try:
            payload = response.json()
            choice = payload["choices"][0]
            provider_message = choice["message"]
            tool_calls = [self._parse_tool_call(item) for item in provider_message.get("tool_calls", [])]
            usage = payload.get("usage", {})
            return ModelResponse(
                message=Message(
                    role=Role.ASSISTANT,
                    content=provider_message.get("content"),
                    tool_calls=tool_calls,
                ),
                usage=Usage(
                    input_tokens=usage.get("prompt_tokens", 0),
                    output_tokens=usage.get("completion_tokens", 0),
                ),
                finish_reason=choice.get("finish_reason"),
            )
        except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ModelResponseError("Malformed model response") from exc

    @staticmethod
    def _serialize_message(message: Message) -> dict[str, Any]:
        value: dict[str, Any] = {"role": message.role.value, "content": message.content}
        if message.name is not None:
            value["name"] = message.name
        if message.tool_call_id is not None:
            value["tool_call_id"] = message.tool_call_id
        if message.tool_calls:
            value["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(call.arguments, ensure_ascii=False),
                    },
                }
                for call in message.tool_calls
            ]
        return value

    @staticmethod
    def _serialize_tool(tool: ToolDefinition) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.input_schema,
            },
        }

    @staticmethod
    def _parse_tool_call(value: dict[str, Any]) -> ToolCall:
        function = value["function"]
        arguments = json.loads(function["arguments"])
        if not isinstance(arguments, dict):
            raise ValueError("tool arguments must be an object")
        return ToolCall(id=value["id"], name=function["name"], arguments=arguments)
