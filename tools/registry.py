"""Register tools behind one execute() interface."""

from __future__ import annotations

from typing import Any

from services.errors import AgentError
from tools.context import ToolContext


class ToolRegistry:
    """Discover and run tools by name."""

    def __init__(self) -> None:
        self._tools: dict[str, Any] = {}

    def register(self, tool: Any) -> None:
        self._tools[tool.name] = tool

    def names(self) -> list[str]:
        return sorted(self._tools)

    def get(self, name: str) -> Any:
        if name not in self._tools:
            raise AgentError(f"Unsupported tool: {name}", "unsupported_tool")
        return self._tools[name]

    def descriptions(self) -> list[dict[str, Any]]:
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "arguments": tool.argument_schema,
            }
            for tool in self._tools.values()
        ]

    def execute(self, name: str, arguments: dict, context: ToolContext | None = None) -> dict:
        tool = self.get(name)
        return tool.execute(arguments, context)
