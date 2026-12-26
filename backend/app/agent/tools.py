"""Agent-only permissions and projection around the existing MCP executor."""
from dataclasses import dataclass
from time import monotonic
from typing import get_args
from uuid import UUID

from anyio import to_thread

from ..mcp import tools as registry
from ..schemas.accounts import Allergen
from ..schemas.agent import ToolTrace
from .provider import Call
from .policy import Policy

# New MCP functionality stays inaccessible until explicitly reviewed.
ALLOWED = frozenset({
    "search_restaurants", "get_menu", "view_cart", "add_to_cart", "update_cart_item",
    "remove_cart_item", "clear_cart", "list_addresses", "add_address", "preview_order", "track_order",
})
ALIASES = {"peanuts": "peanut", "milk": "dairy"}
ALLERGENS = frozenset(get_args(Allergen))


def _parameter(schema):
    # The registry's optional fields use T | null. Advertise omission instead.
    if "anyOf" in schema:
        schema = next(option for option in schema["anyOf"] if option["type"] != "null")
    out = {key: schema[key] for key in ("type", "enum", "minimum", "maximum", "maxItems",
                                       "pattern", "minLength", "maxLength", "additionalProperties")
           if key in schema}
    if "exclusiveMinimum" in schema and schema["type"] == "integer":
        out["minimum"] = schema["exclusiveMinimum"] + 1
    if "items" in schema:
        out["items"] = _parameter(schema["items"])
    if "properties" in schema:
        out["properties"] = {k: _parameter(v) for k, v in schema["properties"].items()}
        if schema.get("required"):
            out["required"] = schema["required"]
    return out


_HINTS = {
    "restaurant_id": "Required menu ID, e.g. R042. Never pass a restaurant name or parentheses.",
    "name": "Restaurant name filter only, not a dish or ingredient.",
    "spice_level": "Exact integer 0-5. Omit for spicy (server checks 4-5); never send a range.",
    "max_price": "Inclusive whole INR per dish; omit currency symbols.",
    "allergens": "Array of excluded allergen labels. Omit if unspecified.",
}


def _declaration(tool):
    schema = _parameter(tool.inputSchema)
    if tool.name in {"search_restaurants", "get_menu"}:
        for key, field in schema["properties"].items():
            if key in _HINTS:
                field["description"] = _HINTS[key]
    return {"name": tool.name, "description": tool.description, "parametersJsonSchema": schema}


DECLARATIONS = [
    _declaration(t)
    for t in registry.DEFINITIONS if t.name in ALLOWED
]


def _normalize(args: dict) -> dict:
    if "allergens" not in args:
        return args
    labels = args["allergens"]
    if not isinstance(labels, list) or not all(isinstance(x, str) for x in labels):
        raise ValueError("invalid_arguments")
    labels = [ALIASES.get(label, label) for label in labels]
    if not ALLERGENS.issuperset(labels):
        raise ValueError("unsupported_allergen")
    return {**args, "allergens": labels}


def for_provider(payload: dict) -> dict:
    # The model needs selection IDs, not full saved addresses or coordinates.
    if "addresses" in payload:
        return {"addresses": [for_provider(row) for row in payload["addresses"]]}
    if "address" in payload:
        return {"id": payload["id"], "city": payload["city"]}
    if "delivery" in payload:
        return {**payload, "delivery": for_provider(payload["delivery"])}
    return payload


@dataclass(frozen=True)
class Prepared:
    name: str
    args: dict
    write_key: tuple | None
    policy: Policy | None = None


def prepare(call: Call, writes: set[tuple]) -> Prepared | ToolTrace:
    """Preflight every call in a round before executing even the first mutation."""
    tool = registry.TOOLS.get(call.name)

    def reject(code: str):
        return ToolTrace(tool=call.name if tool else "unknown", ok=False, code=code, latency_ms=0)

    if tool is None:
        return reject("unknown_tool")
    if call.name not in ALLOWED:
        return reject("approval_unavailable")
    try:
        args = _normalize(call.args)
    except ValueError as exc:
        return reject(str(exc))
    try:
        registry.validate_arguments(tool, args)
    except (ValueError, TypeError, RecursionError):
        return reject("invalid_arguments")
    key = None
    if not tool.read_only and call.name != "track_order":
        key = (call.name, args.get("dish_id"))
        if key in writes:
            return reject("duplicate_mutation")
        writes.add(key)
    return Prepared(call.name, args, key)


async def dispatch(subject: UUID, call: Prepared) -> tuple[ToolTrace, dict]:
    start = monotonic()
    result = await to_thread.run_sync(registry.execute, subject, call.name, call.args, call.policy)
    data = result.structuredContent
    code = data["error"]["code"] if result.isError else None
    trace = ToolTrace(tool=call.name, ok=not result.isError, code=code,
                      latency_ms=round((monotonic() - start) * 1000))
    payload = {} if result.isError else dict(data)
    payload.pop("confirmation_id", None)
    return trace, payload
