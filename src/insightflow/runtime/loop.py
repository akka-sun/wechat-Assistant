import asyncio
import json

from pydantic import ValidationError

from insightflow.domain.models import AgentRequest, AgentResult
from insightflow.runtime.context import ContextManager
from insightflow.runtime.errors import MaxStepsExceeded, ModelTimeoutError, StructuredOutputError
from insightflow.runtime.events import EventSink, RuntimeEvent
from insightflow.runtime.messages import Message, Role
from insightflow.runtime.model import ModelPort
from insightflow.runtime.tools import ToolRegistry, ToolResult


class AgentRuntime:
    def __init__(
        self,
        *,
        model: ModelPort,
        tools: ToolRegistry,
        event_sink: EventSink | None = None,
        context_manager: ContextManager | None = None,
        max_steps: int = 6,
        timeout_seconds: float = 30.0,
        context_budget: int = 20_000,
    ) -> None:
        self._model = model
        self._tools = tools
        self._event_sink = event_sink
        self._context = context_manager or ContextManager()
        self._max_steps = max_steps
        self._timeout_seconds = timeout_seconds
        self._context_budget = context_budget

    async def run(
        self,
        request: AgentRequest,
        seed_messages: list[Message] | None = None,
    ) -> AgentResult:
        messages = seed_messages or self._context.build(request, [], [])
        repair_attempted = False
        await self._emit(request, "run_started", 0, {"objective": request.objective})

        for step in range(1, self._max_steps + 1):
            messages = self._context.compact(messages, self._context_budget)
            await self._emit(request, "model_started", step, {})
            try:
                async with asyncio.timeout(self._timeout_seconds):
                    response = await self._model.complete(
                        messages,
                        self._tools.definitions(),
                        self._timeout_seconds,
                    )
            except TimeoutError as exc:
                await self._emit(request, "model_failed", step, {"code": "model_timeout"})
                raise ModelTimeoutError("Model request timed out") from exc
            await self._emit(
                request,
                "model_completed",
                step,
                {"usage": response.usage.model_dump()},
            )
            messages.append(response.message)

            if response.message.tool_calls:
                for call in response.message.tool_calls:
                    await self._emit(request, "tool_started", step, {"tool": call.name})
                    result = await self._tools.execute(call.name, call.arguments)
                    await self._emit(
                        request,
                        "tool_completed" if result.ok else "tool_failed",
                        step,
                        {"tool": call.name},
                    )
                    messages.append(self._tool_message(call.id, call.name, result))
                continue

            try:
                result = AgentResult.model_validate_json(response.message.content or "")
            except (ValidationError, ValueError):
                if repair_attempted:
                    await self._emit(request, "run_failed", step, {"code": "invalid_output"})
                    raise StructuredOutputError("Model did not return valid AgentResult JSON")
                repair_attempted = True
                messages.append(
                    Message(
                        role=Role.USER,
                        content=(
                            "Return only valid AgentResult JSON with title, summary, claims, "
                            "and output_type. Repair the previous response."
                        ),
                    )
                )
                continue

            await self._emit(request, "run_completed", step, {"output_type": result.output_type})
            return result

        await self._emit(
            request,
            "run_failed",
            self._max_steps,
            {"code": "max_steps_exceeded"},
        )
        raise MaxStepsExceeded(f"Agent exceeded {self._max_steps} model turns")

    @staticmethod
    def _tool_message(call_id: str, name: str, result: ToolResult) -> Message:
        return Message(
            role=Role.TOOL,
            name=name,
            tool_call_id=call_id,
            content=json.dumps(result.model_dump(mode="json"), ensure_ascii=False, sort_keys=True),
        )

    async def _emit(
        self,
        request: AgentRequest,
        event_type: str,
        step: int,
        payload: dict,
    ) -> None:
        if self._event_sink is None:
            return
        await self._event_sink.emit(
            RuntimeEvent(
                trace_id=request.run_id,
                event_type=event_type,
                step=step,
                payload=payload,
            )
        )
