import httpx
import pytest
import respx

from insightflow.runtime.errors import (
    ModelAuthenticationError,
    ModelRateLimitError,
    ModelResponseError,
    ModelTimeoutError,
)
from insightflow.runtime.messages import Message, Role
from insightflow.runtime.openai_model import OpenAICompatibleModel


def model(client: httpx.AsyncClient) -> OpenAICompatibleModel:
    return OpenAICompatibleModel(
        client=client,
        base_url="https://llm.example/v1",
        api_key="top-secret-key",
        model_name="research-model",
    )


@pytest.mark.asyncio
@respx.mock
async def test_openai_model_translates_message_tool_call_and_usage() -> None:
    route = respx.post("https://llm.example/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call-1",
                                    "type": "function",
                                    "function": {
                                        "name": "search_items",
                                        "arguments": '{"query":"memory"}',
                                    },
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 7},
            },
        )
    )
    async with httpx.AsyncClient() as client:
        response = await model(client).complete(
            [Message(role=Role.USER, content="Find memory updates")], [], 3.0
        )

    assert route.calls[0].request.headers["authorization"] == "Bearer top-secret-key"
    assert response.message.tool_calls[0].name == "search_items"
    assert response.message.tool_calls[0].arguments == {"query": "memory"}
    assert response.usage.input_tokens == 12
    assert response.usage.output_tokens == 7


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "error_type"),
    [(401, ModelAuthenticationError), (429, ModelRateLimitError)],
)
@respx.mock
async def test_openai_model_maps_http_errors_without_leaking_key(
    status_code: int, error_type: type[Exception]
) -> None:
    respx.post("https://llm.example/v1/chat/completions").mock(
        return_value=httpx.Response(status_code, text="provider mentioned top-secret-key")
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(error_type) as caught:
            await model(client).complete([Message(role=Role.USER, content="x")], [], 3.0)

    assert "top-secret-key" not in str(caught.value)


@pytest.mark.asyncio
@respx.mock
async def test_openai_model_maps_timeout_to_sanitized_error() -> None:
    respx.post("https://llm.example/v1/chat/completions").mock(
        side_effect=httpx.ReadTimeout("request leaked top-secret-key")
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(ModelTimeoutError) as caught:
            await model(client).complete([Message(role=Role.USER, content="x")], [], 0.1)

    assert "top-secret-key" not in str(caught.value)


@pytest.mark.asyncio
@respx.mock
async def test_openai_model_rejects_malformed_success_response() -> None:
    respx.post("https://llm.example/v1/chat/completions").mock(
        return_value=httpx.Response(200, json={"choices": []})
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(ModelResponseError, match="Malformed model response"):
            await model(client).complete([Message(role=Role.USER, content="x")], [], 3.0)
