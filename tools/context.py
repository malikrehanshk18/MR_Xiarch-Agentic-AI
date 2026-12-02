"""Values a tool may use from the current run. Tools do not read global state."""

from dataclasses import dataclass, field


@dataclass
class ToolContext:
    """Text and numbers the calculator is allowed to use."""

    allowed_text: str = ""
    prior_values: list[float] = field(default_factory=list)
