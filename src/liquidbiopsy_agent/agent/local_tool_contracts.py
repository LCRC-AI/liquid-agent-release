"""Local-only, deterministic discovery of authoritative scientific schemas.

Activation changes a model's visible contract, not scientific authorization,
host resource grants, input readiness, or the controller's strict validation.
No executable schemas are ever read from a transcript.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json

from .codex_transport import CodexError

DESCRIPTOR_NAME = "describe_tool_contract"
PROTOCOL = "local-tool-contracts-v1"
STAGED_INSTRUCTIONS = (
    "\nLocal configure-tool contracts are staged. All authorized tool names and "
    "descriptions remain listed. Before calling a configure tool, call "
    "describe_tool_contract alone with its exact tool_name. Only that one "
    "configure schema is then active. Contract discovery does not authorize "
    "configuration, scientific execution, or host resource use; existing user "
    "instructions and all scientific prerequisites still apply."
)


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class DescriptorRequest:
    tool_name: str

    @classmethod
    def parse(cls, arguments: dict, names: tuple[str, ...]) -> "DescriptorRequest":
        if (not isinstance(arguments, dict) or set(arguments) != {"tool_name"}
                or not isinstance(arguments["tool_name"], str) or arguments["tool_name"] not in names):
            raise CodexError("Contract discovery requires exactly one declared configure tool_name; no partial batch was executed.")
        return cls(arguments["tool_name"])


class LocalToolContracts:
    """Own a fixed trusted catalog and, at most, one active configure schema."""

    def __init__(self, tools: list[dict]) -> None:
        # Round-trip only the controller-supplied code catalog, never a saved
        # schema. Each wire response receives its own copy.
        self._catalog = json.loads(canonical_json(tools))
        self._by_name = {tool["function"]["name"]: tool for tool in self._catalog}
        if len(self._by_name) != len(self._catalog) or DESCRIPTOR_NAME in self._by_name:
            raise CodexError("The local scientific catalog has duplicate or reserved tool names.")
        self.configure_names = tuple(name for name in self._by_name if name.startswith("configure_"))
        self.catalog_sha256 = _digest(self._catalog)
        self.active_name: str | None = None

    def schema_sha256(self, name: str) -> str:
        return _digest(self._by_name[name]["function"]["parameters"])

    def wire_tools(self) -> list[dict]:
        tools = deepcopy(self._catalog)
        for tool in tools:
            name = tool["function"]["name"]
            if name in self.configure_names and name != self.active_name:
                tool["function"]["parameters"] = {
                    "type": "object", "properties": {}, "additionalProperties": False,
                    "description": "Inactive contract. Call describe_tool_contract alone with this tool_name before submitting its parameters. Discovery grants no permission to configure or execute science.",
                }
        tools.append({"type": "function", "function": {
            "name": DESCRIPTOR_NAME,
            "description": "Read an exact authoritative configure schema and activate it for the next local completion. Call this descriptor alone. This read-only discovery does not validate source material, configure a study, run analysis, change a model, grant resource rights, or authorize any scientific action.",
            "parameters": {"type": "object", "properties": {
                "tool_name": {"type": "string", "enum": list(self.configure_names)}},
                "required": ["tool_name"], "additionalProperties": False},
        }})
        return tools

    def validate_batch(self, calls: list[dict]) -> None:
        # Validate against activation at completion entry, before returning
        # even an ordinary tool event. A descriptor cannot activate another
        # call in the same returned batch.
        for call in calls:
            name = call["function"]["name"]
            if name in self.configure_names and name != self.active_name:
                raise CodexError("A configure contract is inactive. Call describe_tool_contract alone first; no partial batch was executed.")
            if name == DESCRIPTOR_NAME:
                DescriptorRequest.parse(json.loads(call["function"]["arguments"]), self.configure_names)
                if len(calls) != 1:
                    raise CodexError("Call describe_tool_contract alone; no partial batch was executed.")

    def describe(self, arguments: dict) -> tuple[str, dict]:
        request = DescriptorRequest.parse(arguments, self.configure_names)
        tool = self._by_name[request.tool_name]["function"]
        return request.tool_name, {
            "tool_name": request.tool_name, "description": tool["description"],
            "input_schema": deepcopy(tool["parameters"]),
            "schema_sha256": self.schema_sha256(request.tool_name),
            "catalog_sha256": self.catalog_sha256,
            "scope": "Contract discovery only; no scientific, user, host-resource or readiness authorization.",
        }

    def activate(self, name: str) -> None:
        if name not in self.configure_names:
            raise CodexError("Cannot activate a tool outside the authoritative configure catalog.")
        self.active_name = name

    def state(self, *, thread_id: str, profile: str) -> dict:
        return {"protocol": PROTOCOL, "thread_id": thread_id, "profile": profile,
                "catalog_sha256": self.catalog_sha256, "active_name": self.active_name,
                "schema_sha256": self.schema_sha256(self.active_name) if self.active_name else None}

    def restore(self, state, *, thread_id: str, profile: str) -> bool:
        self.active_name = None
        if not isinstance(state, dict):
            return False
        if (state.get("protocol") != PROTOCOL or state.get("thread_id") != thread_id
                or state.get("profile") != profile or state.get("catalog_sha256") != self.catalog_sha256):
            return False
        name = state.get("active_name")
        if name is None:
            return state.get("schema_sha256") is None
        if name not in self.configure_names or state.get("schema_sha256") != self.schema_sha256(name):
            return False
        # Extra saved schema/config/grant fields are inert. Regenerate the only
        # executable schema from code; do not deserialize supplied objects.
        self.active_name = name
        return True
