"""Tool registry: pure Python functions + JSON schemas, exposed to the agent, MCP and REST.

kind:
  read   - free to call
  write  - never executes directly: creates an approval request the owner must approve
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict
    fn: Callable[..., Any]
    kind: str = "read"

    def anthropic_spec(self) -> dict:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}


TOOLS: dict[str, Tool] = {}


def tool(name: str, description: str, properties: dict | None = None, required: list[str] | None = None,
         kind: str = "read"):
    schema = {"type": "object", "properties": properties or {}, "additionalProperties": False}
    if required:
        schema["required"] = required

    def deco(fn):
        TOOLS[name] = Tool(name=name, description=description, input_schema=schema, fn=fn, kind=kind)
        return fn

    return deco


def ensure_loaded() -> dict[str, Tool]:
    if not TOOLS:
        from . import core  # noqa: F401  (registers the tools)
    return TOOLS


def call(name: str, args: dict | None = None) -> Any:
    ensure_loaded()
    if name not in TOOLS:
        raise KeyError(f"unknown tool {name}")
    t = TOOLS[name]
    args = dict(args or {})
    allowed = set(t.input_schema.get("properties", {}))
    unknown = set(args) - allowed
    if unknown:
        raise ValueError(f"unknown arguments for {name}: {sorted(unknown)}")
    return t.fn(**args)


def to_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
