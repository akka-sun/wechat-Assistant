import asyncio
import json

from pydantic import ValidationError

from insightflow.domain.models import AgentRequest, AgentResult
from insightflow.runtime.context import AGENT_RESULT_SCHEMA, ContextManager
from insightflow.runtime.errors import (
    ContextBudgetExceeded,
    MaxStepsExceeded,
    ModelTimeoutError,
    StructuredOutputError,
)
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
        emit_content: bool = False,
    ) -> None:
        self._model = model
        self._tools = tools
        self._event_sink = event_sink
        self._context = context_manager or ContextManager()
        self._max_steps = max_steps
        self._timeout_seconds = timeout_seconds
        self._context_budget = context_budget
        self._emit_content = emit_content

    async def run(
        self,
        request: AgentRequest,
        seed_messages: list[Message] | None = None,
    ) -> AgentResult:
        messages = seed_messages or self._context.build(request, [], [])
        repair_attempted = False
        last_input_tokens = 0
        semantic_compactions = 0
        await self._emit(request, "run_started", 0, {"objective": request.objective})

        for step in range(1, self._max_steps + 1):
            try:
                compaction = await self._context.compact(
                    messages,
                    last_input_tokens=last_input_tokens,
                    trace_id=request.run_id,
                    semantic_compactions=semantic_compactions,
                )
            except ContextBudgetExceeded:
                await self._emit(
                    request,
                    "context_budget_exceeded",
                    step,
                    {"semantic_compactions": semantic_compactions + 1},
                )
                raise
            messages = compaction.messages
            if compaction.persisted_artifact_count:
                await self._emit(
                    request,
                    "context_artifact_persisted",
                    step,
                    {"count": compaction.persisted_artifact_count},
                )
            if compaction.strategy != "none":
                await self._emit(
                    request,
                    "context_pressure_detected",
                    step,
                    {"before_tokens": compaction.before_estimated_tokens},
                )
            if compaction.strategy in {"semantic", "fallback"}:
                await self._emit(
                    request,
                    "context_compaction_started",
                    step,
                    {"strategy": compaction.strategy},
                )
                await self._emit(
                    request,
                    "context_compaction_completed"
                    if compaction.strategy == "semantic"
                    else "context_compaction_fallback",
                    step,
                    {
                        "strategy": compaction.strategy,
                        "before_tokens": compaction.before_estimated_tokens,
                        "after_tokens": compaction.after_estimated_tokens,
                        "removed_tool_results": compaction.removed_tool_results,
                        "preserved_evidence_count": compaction.preserved_evidence_count,
                        "summary_usage": compaction.summary_usage.model_dump(),
                        "cache_hit": compaction.cache_hit,
                    },
                )
            if compaction.strategy == "semantic":
                semantic_compactions += 1
            final_turn = step == self._max_steps
            if final_turn:
                messages.append(
                    Message(
                        role=Role.USER,
                        content=(
                            "This is the final model turn. Do not call tools. "
                            "Synthesize the best possible AgentResult JSON from the evidence "
                            "already available. State uncertainty and missing evidence clearly."
                        ),
                    )
                )
            model_started_payload = {}
            if self._emit_content:
                model_started_payload["messages"] = [
                    message.model_dump(mode="json", exclude_none=True, exclude_defaults=True)
                    for message in messages
                ]
            await self._emit(request, "model_started", step, model_started_payload)
            try:
                async with asyncio.timeout(self._timeout_seconds):
                    response = await self._model.complete(
                        messages,
                        [] if final_turn else self._tools.definitions(),
                        self._timeout_seconds,
                    )
            except TimeoutError as exc:
                await self._emit(request, "model_failed", step, {"code": "model_timeout"})
                raise ModelTimeoutError("Model request timed out") from exc
            model_completed_payload = {"usage": response.usage.model_dump()}
            if self._emit_content:
                model_completed_payload["message"] = response.message.model_dump(
                    mode="json", exclude_none=True, exclude_defaults=True
                )
            await self._emit(
                request,
                "model_completed",
                step,
                model_completed_payload,
            )
            last_input_tokens = response.usage.input_tokens
            messages.append(response.message)

            if response.message.tool_calls:
                for call in response.message.tool_calls:
                    tool_started_payload = {"tool": call.name}
                    if self._emit_content:
                        tool_started_payload["arguments"] = call.arguments
                    await self._emit(request, "tool_started", step, tool_started_payload)
                    result = await self._tools.execute(call.name, call.arguments)
                    tool_completed_payload = {"tool": call.name}
                    if self._emit_content:
                        tool_completed_payload["result"] = result.model_dump(mode="json")
                    await self._emit(
                        request,
                        "tool_completed" if result.ok else "tool_failed",
                        step,
                        tool_completed_payload,
                    )
                    messages.append(self._tool_message(call.id, call.name, result))
                continue

            try:
                result = AgentResult.model_validate_json(response.message.content or "")
            except (ValidationError, ValueError) as exc:
                if repair_attempted:
                    await self._emit(request, "run_failed", step, {"code": "invalid_output"})
                    raise StructuredOutputError("Model did not return valid AgentResult JSON")
                repair_attempted = True
                messages.append(
                    Message(
                        role=Role.USER,
                        content=(
                            "Return only valid AgentResult JSON. Repair the previous response; "
                            "do not add Markdown fences or commentary. Validation error: "
                            f"{exc}. Exact JSON Schema: {AGENT_RESULT_SCHEMA}"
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
