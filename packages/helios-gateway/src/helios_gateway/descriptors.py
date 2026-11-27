from __future__ import annotations

from typing import Any, Literal

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import BaseModel

from helios_core import hash_json
from helios_core.mcp import HELIOS_SEMANTICS

HASHED_FIELDS = ("name", "title", "description", "inputSchema", "outputSchema", "annotations", "_meta")


def descriptor_hash(tool: dict[str, Any]) -> str:
    return hash_json({k: tool[k] for k in HASHED_FIELDS if k in tool})


def _schema_ok(schema: Any) -> bool:
    if schema is None:
        return True
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError:
        return False
    return isinstance(schema, dict)


class CapabilityDescriptor(BaseModel):
    tool_ref: str
    server_name: str
    server_version: str
    name: str
    title: str | None
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] | None
    annotations: dict[str, Any]
    inputs: list[dict[str, Any]]
    outputs: list[dict[str, Any]]
    coverage: dict[str, Any] | None
    cost: dict[str, Any] | None
    data_license: str | None
    trust_tier: str
    annotation_source: Literal["server_meta", "none"]
    schemas_valid: bool
    descriptor_hash: str

    @property
    def read_only(self) -> bool:
        return self.annotations.get("readOnlyHint") is True and self.annotations.get("destructiveHint") is not True


def describe(tool: dict[str, Any], *, server_name: str, server_version: str, trust_tier: str) -> CapabilityDescriptor:
    semantics = (tool.get("_meta") or {}).get(HELIOS_SEMANTICS) or {}
    input_schema = tool.get("inputSchema") or {"type": "object"}
    output_schema = tool.get("outputSchema")
    return CapabilityDescriptor(
        tool_ref=f"{server_name}@{server_version}#{tool['name']}",
        server_name=server_name,
        server_version=server_version,
        name=tool["name"],
        title=tool.get("title"),
        description=tool.get("description", ""),
        input_schema=input_schema,
        output_schema=output_schema,
        annotations=tool.get("annotations") or {},
        inputs=semantics.get("inputs") or [],
        outputs=semantics.get("outputs") or [],
        coverage=semantics.get("coverage"),
        cost=semantics.get("cost"),
        data_license=semantics.get("data_license"),
        trust_tier=trust_tier,
        annotation_source="server_meta" if semantics else "none",
        schemas_valid=_schema_ok(input_schema) and _schema_ok(output_schema),
        descriptor_hash=descriptor_hash(tool),
    )
