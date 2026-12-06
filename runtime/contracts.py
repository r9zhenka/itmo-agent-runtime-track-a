"""Schemas use a deliberately small JSON Schema subset, validated below."""
from .common import Fault


def string(limit=4096):
    return {"type": "string", "minLength": 1, "maxLength": limit}


def obj(properties, required=None):
    return {"type": "object", "properties": properties,
            "required": list(properties) if required is None else required,
            "additionalProperties": False}


ID = {**string(64), "pattern": "^[a-zA-Z0-9_-]+$"}
MODE = {"type": "string", "enum": ["ro", "rw"]}
TOOLS = {
    "RunCommand": obj({"command": string(16000)}),
    "ReadFile": obj({"path": string()}),
    "WriteFile": obj({"path": string(), "content": {"type": "string", "maxLength": 65536}}),
    "ListFiles": obj({"path": string()}),
    "SearchFiles": obj({"path": string(), "pattern": string(200)}),
}


PLAN_ITEM = obj({"id": ID, "content": string(1000),
                 "status": {"enum": ["pending", "in_progress", "completed", "cancelled"]}})
PLAN_WRITE = obj({"revision": {"type": "integer", "minimum": 0},
                  "items": {"type": "array", "minItems": 1, "maxItems": 32, "items": PLAN_ITEM}})
PLAN_SNAPSHOT = obj({"v": {"const": 0}, "session_id": ID, "run_id": ID,
    "revision": {"type": "integer", "minimum": 0},
    "items": {"type": "array", "minItems": 0, "maxItems": 32, "items": PLAN_ITEM},
    "state": {"enum": ["running", "success", "error", "cancelled", "interrupted"]},
    "updated_at": {"type": "number"}})
LEGACY_TOOLS = ("RunCommand", "ReadFile", "WriteFile")
READ_ONLY_TOOLS = ("ReadFile", "ListFiles", "SearchFiles")


def message(op, fields):
    return obj({"v": {"const": 0, "type": "integer"}, "op": {"const": op}, **fields})


SANDBOX = {
    "provision": message("provision", {"session_id": ID, "workspace": string(), "mode": MODE}),
    "exec": message("exec", {"session_id": ID, "operation_id": ID,
        "tool": {"enum": list(TOOLS)}, "arguments": {"type": "object"},
        "timeout_s": {"type": "number", "minimum": 0.1, "maximum": 120}}),
    **{op: message(op, {"session_id": ID}) for op in ("collect", "cancel", "release")},
}
# Tenant identity is assigned by the gateway/harness, never by a public client.
SANDBOX["provision"]["properties"]["owner"] = string(128)

SANDBOX["start"] = message("start", {key: value for key, value in SANDBOX["exec"]["properties"].items()
                                      if key not in ("v", "op")})
SANDBOX["events"] = message("events", {"session_id": ID, "after": {"type": "integer", "minimum": 0}})

CLIENT = {
    "create": message("create", {"request_id": ID, "workspace": string(), "mode": MODE}),
    "message": message("message", {"session_id": ID, "request_id": ID, "text": string(16000)}),
    **{op: message(op, {"session_id": ID}) for op in ("collect", "cancel", "release")},
}


CLIENT["history_list"] = obj({"v": {"const": 0, "type": "integer"}, "op": {"const": "history_list"},
    "limit": {"type": "integer", "minimum": 1, "maximum": 100},
    "before": {"type": "integer", "minimum": 1}}, required=["v", "op"])
CLIENT["history_get"] = obj({"v": {"const": 0, "type": "integer"}, "op": {"const": "history_get"},
    "session_id": ID, "after": {"type": "integer", "minimum": 0},
    "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, required=["v", "op", "session_id"])

CLIENT["plan_get"] = message("plan_get", {"session_id": ID, "run_id": ID})

# Owner is supplied only by the authenticated gateway, never by its caller.
HARNESS = {**CLIENT, **{op: {**CLIENT[op], "properties": {**CLIENT[op]["properties"], "owner": string(128)}}
                        for op in ("create", "history_list", "history_get", "plan_get")}}


def validate(value, schema, path="request"):
    import re
    types = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float)}
    kind = schema.get("type")
    if kind and (not isinstance(value, types[kind]) or (kind in ("integer", "number") and isinstance(value, bool))):
        raise Fault("validation", f"{path}: expected {kind}")
    if "const" in schema and value != schema["const"]:
        raise Fault("validation", f"{path}: invalid constant")
    if "enum" in schema and value not in schema["enum"]:
        raise Fault("validation", f"{path}: unsupported value")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        if not set(schema.get("required", [])).issubset(value):
            raise Fault("validation", f"{path}: missing required fields")
        if schema.get("additionalProperties") is False and set(value) - set(props):
            raise Fault("validation", f"{path}: unknown fields")
        for key in value.keys() & props.keys():
            validate(value[key], props[key], path + "." + key)
    if isinstance(value, str):
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 1_000_000):
            raise Fault("validation", f"{path}: invalid length")
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            raise Fault("validation", f"{path}: invalid identifier")
    if isinstance(value, list):
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", 1_000_000):
            raise Fault("validation", f"{path}: invalid array length")
        if "items" in schema:
            for index, item in enumerate(value):
                validate(item, schema["items"], f"{path}[{index}]")
    if kind in ("number", "integer"):
        import math
        if not math.isfinite(value) or not schema.get("minimum", -1e99) <= value <= schema.get("maximum", 1e99):
            raise Fault("validation", f"{path}: outside allowed range")


def validate_request(body, contracts):
    op = body.get("op")
    if not isinstance(op, str) or op not in contracts:
        raise Fault("validation", "Unknown operation")
    validate(body, contracts[op])
    return op


def tool_definitions(names=LEGACY_TOOLS):
    descriptions = {
        "RunCommand": "Run a shell command in /work. Inspect exit_code, stdout and stderr. Shell state does not persist.",
        "ReadFile": "Read a UTF-8 file relative to /work (maximum 64 KiB).",
        "WriteFile": "Write a UTF-8 file relative to /work, creating parent directories.",
        "ListFiles": "List immediate safe entries in a directory relative to /work. Use path='.' for its root. Bounded output reports truncation.",
        "SearchFiles": "Search a literal substring in bounded UTF-8 files under a directory relative to /work. No regex or shell. Check truncated.",
    }
    return [{"type": "function", "function": {"name": name,
             "description": descriptions[name], "parameters": schema}}
            for name in names for schema in (TOOLS[name],)]
