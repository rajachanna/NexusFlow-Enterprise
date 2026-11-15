"""Restricted declarative workflow DSL; intentionally no arbitrary code or HTTP actions."""
import re

NODE_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")
PATH_RE = re.compile(r"^\$\.(payload|vars)(?:\.(?!__)[A-Za-z_][A-Za-z0-9_]{0,39}){0,7}$")
TYPES = {"start", "set", "condition", "approval", "notify", "end"}
OPS = {"eq", "neq", "gt", "gte", "lt", "lte", "contains", "exists"}


class InvalidGraph(ValueError):
    pass


def safe_value(value):
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    raise InvalidGraph("Only scalar literals or simple $.payload/$.vars paths are supported")


def validate(spec: dict) -> dict:
    if not isinstance(spec, dict) or set(spec) != {"start", "nodes"}:
        raise InvalidGraph("Graph must have only 'start' and 'nodes'")
    nodes = spec["nodes"]
    if not isinstance(nodes, list) or not 2 <= len(nodes) <= 64:
        raise InvalidGraph("Graph must contain 2..64 nodes")
    mapping = {}
    for node in nodes:
        if not isinstance(node, dict):
            raise InvalidGraph("Node must be an object")
        ident = node.get("id")
        kind = node.get("type")
        if not isinstance(ident, str) or not NODE_ID_RE.fullmatch(ident) or ident in mapping:
            raise InvalidGraph("Invalid or duplicate node id")
        if kind not in TYPES:
            raise InvalidGraph(f"Unknown node type: {kind}")
        allowed = {"id", "type"}
        if kind in {"start", "set", "approval", "notify"}:
            allowed.add("next")
            if not isinstance(node.get("next"), str):
                raise InvalidGraph(f"{ident}: missing next")
        if kind == "condition":
            allowed |= {"field", "operator", "value", "if_true", "if_false"}
            if node.get("operator") not in OPS or not PATH_RE.fullmatch(str(node.get("field", ""))):
                raise InvalidGraph(f"{ident}: invalid condition")
            if not all(isinstance(node.get(k), str) for k in ("if_true", "if_false")):
                raise InvalidGraph(f"{ident}: missing branch")
            safe_value(node.get("value"))
        if kind == "set":
            allowed.add("assign")
            assign = node.get("assign")
            if not isinstance(assign, dict) or not 1 <= len(assign) <= 12:
                raise InvalidGraph(f"{ident}: assign must be an object of 1..12 keys")
            for key, val in assign.items():
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,39}", key):
                    raise InvalidGraph(f"{ident}: invalid variable key")
                safe_value(val)
                if isinstance(val, str) and val.startswith("$") and not PATH_RE.fullmatch(val):
                    raise InvalidGraph(f"{ident}: invalid reference path")
        if kind in {"notify", "approval"}:
            allowed.add("message")
            message = node.get("message", "")
            if not isinstance(message, str) or not 1 <= len(message) <= 250:
                raise InvalidGraph(f"{ident}: message is required (max 250 chars)")
        if set(node) != allowed:
            raise InvalidGraph(f"{ident}: unexpected/missing fields: {set(node).symmetric_difference(allowed)}")
        mapping[ident] = node
    start = spec.get("start")
    if start not in mapping or mapping[start]["type"] != "start":
        raise InvalidGraph("Graph must start at a start node")
    if sum(n["type"] == "start" for n in nodes) != 1 or not any(n["type"] == "end" for n in nodes):
        raise InvalidGraph("Exactly one start and at least one end required")
    seen = set()
    visiting = set()

    def walk(ident):
        if ident not in mapping:
            raise InvalidGraph(f"Broken edge: {ident}")
        if ident in visiting:
            raise InvalidGraph("Loops are disabled for bounded execution")
        if ident in seen:
            return
        visiting.add(ident)
        n = mapping[ident]
        edges = [n["next"]] if "next" in n else ([n["if_true"], n["if_false"]] if n["type"] == "condition" else [])
        for target in edges:
            walk(target)
        visiting.remove(ident)
        seen.add(ident)

    walk(start)
    if len(seen) != len(nodes):
        raise InvalidGraph("Disconnected nodes are not allowed")
    return spec


def get_path(context: dict, path: str):
    if not PATH_RE.fullmatch(path):
        return None
    node = context
    for part in path[2:].split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
    return node


def value_of(context: dict, raw):
    return get_path(context, raw) if isinstance(raw, str) and PATH_RE.fullmatch(raw) else raw


def compare(left, operator: str, right) -> bool:
    if operator == "exists":
        return left is not None
    if operator == "eq":
        return left == right
    if operator == "neq":
        return left != right
    if operator == "contains":
        return (isinstance(left, str) and isinstance(right, str) and right in left) or (isinstance(left, list) and right in left)
    if isinstance(left, bool) or isinstance(right, bool) or not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
        return False
    return {"gt": lambda: left > right, "gte": lambda: left >= right,
            "lt": lambda: left < right, "lte": lambda: left <= right}[operator]()
