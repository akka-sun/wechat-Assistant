from typing import Protocol

from insightflow.runtime.tools import ToolRegistry
from insightflow.tools.memory_tools import MemoryToolPort, build_memory_tools
from insightflow.tools.search_items import SearchItemsPort, build_search_items_tool
from insightflow.tools.search_web import SearchWebPort, build_search_web_tool
from insightflow.tools.skill_tools import SkillToolPort, build_skill_tools


class ResearchToolDependencies(
    SearchItemsPort,
    SearchWebPort,
    MemoryToolPort,
    SkillToolPort,
    Protocol,
):
    pass


def build_research_tool_registry(dependencies: ResearchToolDependencies) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(build_search_items_tool(dependencies))
    registry.register(build_search_web_tool(dependencies))
    for spec in build_memory_tools(dependencies):
        registry.register(spec)
    for spec in build_skill_tools(dependencies):
        registry.register(spec)
    return registry
