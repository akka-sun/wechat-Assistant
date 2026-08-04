from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from insightflow.runtime.events import EventSink, RuntimeEvent, summarize_arguments


class ToolError(BaseModel):
    code: str
    message: str
    retryable: bool


class ToolResult(BaseModel):
    ok: bool
    output: Any = None
    error: ToolError | None = None


class ToolDefinition(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: Callable[[Any], Awaitable[Any]]

    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=self.name,
            description=self.description,
            input_schema=self.input_model.model_json_schema(),
        )


class ToolRegistry:
    def __init__(
        self,
        *,
        event_sink: EventSink | None = None,
        trace_id: str = "local",
        step: int | None = None,
    ) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._event_sink = event_sink
        self._trace_id = trace_id
        self._step = step

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"duplicate tool: {spec.name}")
        self._tools[spec.name] = spec

    def definitions(self) -> list[ToolDefinition]:
        return [spec.definition() for spec in self._tools.values()]

    def names(self) -> list[str]:
        return list(self._tools)

    async def execute(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        spec = self._tools.get(name)
        if spec is None:
            return ToolResult(
                ok=False,
                error=ToolError(
                    code="unknown_tool",
                    message=f"Tool '{name}' is not registered",
                    retryable=False,
                ),
            )

        await self._emit(
            "tool_started",
            {"tool": name, "arguments": summarize_arguments(arguments)},
        )
        try:
            validated = spec.input_model.model_validate(arguments)
        except ValidationError:
            result = ToolResult(
                ok=False,
                error=ToolError(
                    code="invalid_arguments",
                    message="Invalid tool arguments",
                    retryable=False,
                ),
            )
            await self._emit("tool_failed", {"tool": name, "error": result.error.model_dump()})
            return result

        try:
            output = await spec.handler(validated)
        except Exception:
            result = ToolResult(
                ok=False,
                error=ToolError(
                    code="tool_execution_failed",
                    message="Tool execution failed",
                    retryable=True,
                ),
            )
            await self._emit("tool_failed", {"tool": name, "error": result.error.model_dump()})
            return result

        result = ToolResult(ok=True, output=output)
        await self._emit("tool_completed", {"tool": name})
        return result

    async def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        if self._event_sink is None:
            return
        await self._event_sink.emit(
            RuntimeEvent(
                trace_id=self._trace_id,
                event_type=event_type,
                payload=payload,
                step=self._step,
            )
        )
