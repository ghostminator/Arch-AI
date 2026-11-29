"""Diagram graph, Mermaid import/export, and a simple layout."""

from __future__ import annotations

import json
import re

SHAPES = {"rect", "rounded", "diamond", "cylinder", "person", "circle", "stadium", "flag"}
KINDS = ("flowchart", "c4", "erd", "sequence")

ARROW_SPLIT = re.compile(
    r"\s*(-->|---|-\.->|==>|--o|--x)\s*(?:\|([^|]*)\|\s*)?",
    re.I,
)


def sanitize(raw: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z_]", "_", (raw or "").strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    if not cleaned:
        cleaned = "node"
    if cleaned[0].isdigit():
        cleaned = "n_" + cleaned
    return cleaned


def empty_graph(kind: str = "flowchart") -> dict:
    return {"kind": kind if kind in KINDS else "flowchart", "direction": "LR" if kind == "sequence" else "TD", "nodes": [], "edges": []}


def loads_graph(raw: str, kind: str = "flowchart") -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    graph = normalize_graph(data, data.get("kind") or kind)
    return graph


def dumps_graph(graph: dict) -> str:
    return json.dumps(graph, indent=2)


def normalize_graph(data: dict, kind: str) -> dict:
    kind = kind if kind in KINDS else "flowchart"
    nodes = []
    seen: set[str] = set()
    for index, node in enumerate(data.get("nodes") or []):
        if not isinstance(node, dict):
            continue
        node_id = sanitize(str(node.get("id") or f"n{index + 1}"))
        if node_id in seen:
            node_id = f"{node_id}_{index + 1}"
        seen.add(node_id)
        shape = node.get("shape") if node.get("shape") in SHAPES else "rect"
        columns = _columns(node.get("columns"))
        item = {
            "id": node_id,
            "label": str(node.get("label") or node_id),
            "shape": shape,
            "columns": columns,
        }
        if isinstance(node.get("x"), (int, float)):
            item["x"] = float(node["x"])
        if isinstance(node.get("y"), (int, float)):
            item["y"] = float(node["y"])
        if isinstance(node.get("w"), (int, float)):
            item["w"] = float(node["w"])
        if isinstance(node.get("h"), (int, float)):
            item["h"] = float(node["h"])
        nodes.append(item)
    ids = {node["id"] for node in nodes}
    edges = []
    for index, edge in enumerate(data.get("edges") or []):
        if not isinstance(edge, dict):
            continue
        source = sanitize(str(edge.get("from") or edge.get("source") or ""))
        target = sanitize(str(edge.get("to") or edge.get("target") or ""))
        if source in ids and target in ids and source != target:
            edges.append(
                {
                    "id": f"e{index + 1}",
                    "from": source,
                    "to": target,
                    "label": str(edge.get("label") or ""),
                }
            )
    direction = str(data.get("direction") or ("LR" if kind == "sequence" else "TD")).upper()
    if direction not in {"TD", "LR", "BT", "RL"}:
        direction = "TD"
    graph = {"kind": kind, "direction": direction, "nodes": nodes, "edges": edges}
    layout(graph)
    return graph


def graph_from_ai(payload: dict, fallback_kind: str) -> tuple[dict, str]:
    kind = payload.get("kind") if payload.get("kind") in KINDS else fallback_kind
    mermaid = str(payload.get("mermaid") or "").strip()
    if payload.get("nodes"):
        graph = normalize_graph(payload, kind)
    elif mermaid:
        graph = parse_mermaid(mermaid, kind)
    else:
        graph = empty_graph(kind)
    if not mermaid:
        mermaid = graph_to_mermaid(graph)
    return graph, mermaid


def parse_mermaid(src: str, kind_hint: str = "flowchart") -> dict:
    text = (src or "").strip()
    first = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("%%"):
            first = stripped.lower()
            break
    if first.startswith("sequencediagram"):
        graph = parse_sequence(text)
    elif first.startswith("erdiagram"):
        graph = parse_erd(text)
    elif first.startswith("c4"):
        graph = parse_c4(text)
    else:
        graph = parse_flowchart(text)
    if kind_hint in KINDS:
        graph["kind"] = kind_hint
    layout(graph)
    return graph


def parse_flowchart(src: str) -> dict:
    direction = "TD"
    nodes: dict[str, dict] = {}
    order: list[str] = []
    edges: list[dict] = []

    def add_node(token: str) -> str | None:
        node_id, label, shape = parse_node_token(token)
        if not node_id:
            return None
        if node_id not in nodes:
            nodes[node_id] = {"id": node_id, "label": label, "shape": shape, "columns": []}
            order.append(node_id)
        elif label and label != node_id and nodes[node_id]["label"] == node_id:
            nodes[node_id]["label"] = label
            nodes[node_id]["shape"] = shape
        return node_id

    for raw in src.splitlines():
        line = raw.strip()
        if not line or line.startswith("%%"):
            continue
        low = line.lower()
        if low.startswith(("flowchart", "graph ")):
            parts = line.split()
            if len(parts) > 1 and parts[1].upper() in {"TD", "TB", "LR", "BT", "RL"}:
                direction = "TD" if parts[1].upper() == "TB" else parts[1].upper()
            continue
        if low.startswith(("subgraph", "end", "classdef", "class ", "style ", "click ", "linkstyle", "direction ")):
            continue
        line = line.rstrip(";")
        pieces = ARROW_SPLIT.split(line)
        if len(pieces) == 1:
            add_node(pieces[0])
            continue
        previous = add_node(pieces[0])
        index = 1
        while index + 2 < len(pieces):
            label = (pieces[index + 1] or "").strip()
            nxt = add_node(pieces[index + 2])
            if previous and nxt:
                edges.append({"id": f"e{len(edges) + 1}", "from": previous, "to": nxt, "label": label})
            previous = nxt
            index += 3
    return {
        "kind": "flowchart",
        "direction": direction,
        "nodes": [nodes[node_id] for node_id in order],
        "edges": edges,
    }


def parse_node_token(token: str) -> tuple[str | None, str, str]:
    token = (token or "").strip().strip(";").strip()
    if not token or token.lower() in {"flowchart", "graph"}:
        return None, "", "rect"
    match = re.match(r"([A-Za-z_][\w]*)\s*(.*)$", token, re.S)
    if not match:
        safe = sanitize(token)
        return safe, token.strip('"'), "rect"
    node_id, rest = match.group(1), match.group(2).strip()
    wrappers = (
        ("[(", ")]", "cylinder"),
        ("((", "))", "circle"),
        ("([", "])", "stadium"),
        ("[", "]", "rect"),
        ("(", ")", "rounded"),
        ("{", "}", "diamond"),
        (">", "]", "flag"),
    )
    for opener, closer, shape in wrappers:
        if rest.startswith(opener) and rest.endswith(closer) and len(rest) >= len(opener) + len(closer):
            label = rest[len(opener) : -len(closer)].strip().strip('"').strip("'")
            return node_id, label or node_id, shape
    return node_id, node_id, "rect"


def parse_sequence(src: str) -> dict:
    nodes: list[dict] = []
    index: dict[str, int] = {}
    edges: list[dict] = []

    def ensure(node_id: str, label: str | None = None, shape: str = "rect") -> None:
        if node_id in index:
            return
        index[node_id] = len(nodes)
        nodes.append({"id": node_id, "label": label or node_id, "shape": shape, "columns": []})

    for raw in src.splitlines():
        line = raw.strip().rstrip(";")
        if not line or line.startswith("%%") or line.lower().startswith("sequencediagram"):
            continue
        actor = re.match(r"(actor|participant)\s+([A-Za-z_][\w]*)(?:\s+as\s+(.+))?$", line, re.I)
        if actor:
            ensure(actor.group(2), (actor.group(3) or actor.group(2)).strip().strip('"'), "person" if actor.group(1).lower() == "actor" else "rect")
            continue
        message = re.match(r"([A-Za-z_][\w]*)\s*(?:-+>>|-->>|->>|-->)\s*([A-Za-z_][\w]*)\s*:\s*(.*)$", line)
        if message:
            source, target, label = message.group(1), message.group(2), message.group(3).strip()
            ensure(source)
            ensure(target)
            edges.append({"id": f"e{len(edges) + 1}", "from": source, "to": target, "label": label})
    return {"kind": "sequence", "direction": "LR", "nodes": nodes, "edges": edges}


def parse_erd(src: str) -> dict:
    nodes: dict[str, dict] = {}
    order: list[str] = []
    edges: list[dict] = []
    current: str | None = None

    def ensure(node_id: str) -> None:
        if node_id not in nodes:
            nodes[node_id] = {"id": node_id, "label": node_id, "shape": "rect", "columns": []}
            order.append(node_id)

    for raw in src.splitlines():
        line = raw.strip().rstrip(";")
        if not line or line.startswith("%%") or line.lower().startswith("erdiagram"):
            continue
        if current:
            if line == "}":
                current = None
                continue
            column = re.match(r"([A-Za-z_][\w]*)\s+([A-Za-z_][\w]*)(?:\s+(PK|FK|UK))?$", line, re.I)
            if column:
                nodes[current]["columns"].append(
                    {"type": column.group(1), "name": column.group(2), "key": (column.group(3) or "").upper()}
                )
            continue
        block = re.match(r"([A-Za-z_][\w]*)\s*\{$", line)
        if block:
            ensure(block.group(1))
            current = block.group(1)
            continue
        relation = re.match(r"([A-Za-z_][\w]*)\s+(\S+)\s+([A-Za-z_][\w]*)\s*:\s*(.+)$", line)
        if relation and "--" in relation.group(2):
            source, target = relation.group(1), relation.group(3)
            ensure(source)
            ensure(target)
            edges.append(
                {
                    "id": f"e{len(edges) + 1}",
                    "from": source,
                    "to": target,
                    "label": relation.group(4).strip().strip('"'),
                }
            )
    return {"kind": "erd", "direction": "TD", "nodes": [nodes[node_id] for node_id in order], "edges": edges}


def parse_c4(src: str) -> dict:
    nodes: dict[str, dict] = {}
    order: list[str] = []
    edges: list[dict] = []

    def ensure(node_id: str, label: str, shape: str) -> None:
        if node_id not in nodes:
            nodes[node_id] = {"id": node_id, "label": label, "shape": shape, "columns": []}
            order.append(node_id)

    for raw in src.splitlines():
        line = raw.strip().rstrip(";")
        if not line or line.startswith("%%") or line.lower().startswith("c4") or line.lower().startswith("title "):
            continue
        call = re.match(r"([A-Za-z_][\w]*)\s*\((.*)\)\s*$", line)
        if not call:
            continue
        name = call.group(1)
        args = _split_args(call.group(2))
        if name.lower() in {"rel", "birel", "rel_back", "rel_neighbor"} and len(args) >= 2:
            source, target = sanitize(args[0]), sanitize(args[1])
            label = args[2] if len(args) > 2 else ""
            if source not in nodes:
                ensure(source, source, "rect")
            if target not in nodes:
                ensure(target, target, "rect")
            edges.append({"id": f"e{len(edges) + 1}", "from": source, "to": target, "label": label})
            continue
        if len(args) >= 2 and name.lower() in {
            "person",
            "system",
            "system_ext",
            "systemdb",
            "container",
            "containerdb",
            "component",
            "person_ext",
        }:
            shape = "person" if "person" in name.lower() else "cylinder" if name.lower().endswith("db") else "rect"
            ensure(sanitize(args[0]), args[1], shape)
    return {"kind": "c4", "direction": "TD", "nodes": [nodes[node_id] for node_id in order], "edges": edges}


def graph_to_mermaid(graph: dict) -> str:
    kind = graph.get("kind")
    if kind == "sequence":
        return _sequence_mermaid(graph)
    if kind == "erd":
        return _erd_mermaid(graph)
    if kind == "c4":
        return _c4_mermaid(graph)
    return _flow_mermaid(graph)


def layout(graph: dict) -> None:
    nodes = graph.get("nodes") or []
    if not nodes:
        return
    kind = graph.get("kind")
    if kind == "sequence":
        for index, node in enumerate(nodes):
            node["w"] = _width(node)
            node["h"] = 48
            node.setdefault("x", 40 + index * (node["w"] + 80))
            node.setdefault("y", 24)
        return
    if kind == "erd":
        for index, node in enumerate(nodes):
            count = len(node.get("columns") or [])
            node["w"] = 240
            node["h"] = 48 + 20 * max(count, 1)
            node.setdefault("x", 30 + (index % 3) * 280)
            node.setdefault("y", 30 + (index // 3) * (node["h"] + 50))
        return
    ranks = _ranks(graph)
    layers: dict[int, list[str]] = {}
    for node in nodes:
        layers.setdefault(ranks.get(node["id"], 0), []).append(node["id"])
    positions: dict[str, tuple[float, float]] = {}
    horizontal = graph.get("direction") == "LR"
    for rank, layer in layers.items():
        for index, node_id in enumerate(layer):
            if horizontal:
                positions[node_id] = (40 + rank * 240, 36 + index * 120)
            else:
                positions[node_id] = (36 + index * 230, 36 + rank * 140)
    for node in nodes:
        node["w"] = node.get("w") or _width(node)
        node["h"] = node.get("h") or (96 if node.get("shape") == "diamond" else 68)
        fallback = positions.get(node["id"], (40, 40))
        node.setdefault("x", fallback[0])
        node.setdefault("y", fallback[1])


def new_node_id(graph: dict) -> str:
    taken = {node["id"] for node in graph.get("nodes") or []}
    number = 1
    while f"n{number}" in taken:
        number += 1
    return f"n{number}"


def add_node(graph: dict, label: str = "New step", shape: str = "rect") -> dict:
    node = {
        "id": new_node_id(graph),
        "label": label,
        "shape": shape if shape in SHAPES else "rect",
        "columns": [],
        "x": 48 + 24 * (len(graph["nodes"]) % 6),
        "y": 48 + 24 * (len(graph["nodes"]) % 5),
        "w": 160,
        "h": 68,
    }
    graph["nodes"].append(node)
    return node


def _columns(raw) -> list[dict]:
    columns = []
    if not isinstance(raw, list):
        return columns
    for item in raw:
        if isinstance(item, str):
            columns.append({"name": item, "type": "string", "key": ""})
        elif isinstance(item, dict):
            columns.append(
                {
                    "name": str(item.get("name") or "field"),
                    "type": str(item.get("type") or "string"),
                    "key": str(item.get("key") or ""),
                }
            )
    return columns


def _width(node: dict) -> float:
    label = node.get("label") or node.get("id") or ""
    return float(max(140, min(260, 8 * len(label) + 40)))


def _ranks(graph: dict) -> dict[str, int]:
    ids = [node["id"] for node in graph["nodes"]]
    outgoing = {node_id: [] for node_id in ids}
    indeg = {node_id: 0 for node_id in ids}
    for edge in graph["edges"]:
        if edge["from"] in outgoing and edge["to"] in indeg and edge["from"] != edge["to"]:
            outgoing[edge["from"]].append(edge["to"])
            indeg[edge["to"]] += 1
    from collections import deque

    remaining = dict(indeg)
    queue = deque([node_id for node_id in ids if remaining[node_id] == 0])
    if not queue and ids:
        queue.append(ids[0])
    rank = {node_id: 0 for node_id in ids}
    seen: set[str] = set()
    while queue:
        current = queue.popleft()
        if current in seen:
            continue
        seen.add(current)
        for nxt in outgoing[current]:
            rank[nxt] = max(rank[nxt], rank[current] + 1)
            remaining[nxt] -= 1
            if remaining[nxt] <= 0:
                queue.append(nxt)
    return rank


def _flow_mermaid(graph: dict) -> str:
    lines = [f"flowchart {graph.get('direction') or 'TD'}"]
    for node in graph["nodes"]:
        lines.append(f"    {node['id']}{_shape_token(node)}")
    for edge in graph["edges"]:
        label = (edge.get("label") or "").replace("|", "/")
        if label:
            lines.append(f"    {edge['from']} -->|{label}| {edge['to']}")
        else:
            lines.append(f"    {edge['from']} --> {edge['to']}")
    return "\n".join(lines)


def _shape_token(node: dict) -> str:
    label = (node.get("label") or node["id"]).replace('"', "'").replace("}", "")
    shape = node.get("shape")
    if shape == "cylinder":
        return f'[("{label}")]'
    if shape == "circle":
        return f'(("{label}"))'
    if shape in {"rounded", "stadium"}:
        return f'("{label}")'
    if shape == "diamond":
        return "{" + label + "}"
    return f'["{label}"]'


def _sequence_mermaid(graph: dict) -> str:
    lines = ["sequenceDiagram"]
    for node in graph["nodes"]:
        keyword = "actor" if node.get("shape") == "person" else "participant"
        label = (node.get("label") or node["id"]).replace(":", " ")
        lines.append(f"    {keyword} {node['id']} as {label}")
    for edge in graph["edges"]:
        label = (edge.get("label") or "message").replace(":", " ")
        lines.append(f"    {edge['from']}->>{edge['to']}: {label}")
    return "\n".join(lines)


def _erd_mermaid(graph: dict) -> str:
    lines = ["erDiagram"]
    for node in graph["nodes"]:
        lines.append(f"    {node['id']} {{")
        columns = node.get("columns") or [{"type": "string", "name": "name", "key": ""}]
        for column in columns:
            key = f" {column['key']}" if column.get("key") else ""
            col_type = re.sub(r"\W+", "", column.get("type") or "string") or "string"
            col_name = re.sub(r"\W+", "_", column.get("name") or "field").strip("_") or "field"
            lines.append(f"        {col_type} {col_name}{key}")
        lines.append("    }")
    for edge in graph["edges"]:
        label = edge.get("label") or "relates"
        lines.append(f"    {edge['from']} ||--o{{ {edge['to']} : {label}")
    return "\n".join(lines)


def _c4_mermaid(graph: dict) -> str:
    lines = ["C4Context"]
    for node in graph["nodes"]:
        if node.get("shape") == "person":
            keyword = "Person"
        elif node.get("shape") == "cylinder":
            keyword = "SystemDb"
        else:
            keyword = "System"
        label = (node.get("label") or node["id"]).replace('"', "'")
        lines.append(f'    {keyword}({node["id"]}, "{label}", "")')
    for edge in graph["edges"]:
        label = (edge.get("label") or "uses").replace('"', "'")
        lines.append(f'    Rel({edge["from"]}, {edge["to"]}, "{label}")')
    return "\n".join(lines)


def _split_args(text: str) -> list[str]:
    args: list[str] = []
    buf: list[str] = []
    quote = ""
    for char in text:
        if quote:
            if char == quote:
                quote = ""
            else:
                buf.append(char)
            continue
        if char in {'"', "'"}:
            quote = char
        elif char == ",":
            args.append("".join(buf).strip())
            buf = []
        else:
            buf.append(char)
    if buf:
        args.append("".join(buf).strip())
    return args


def self_test() -> None:
    flow = parse_flowchart("flowchart TD\n    user[User] -->|opens| app(Web app)\n    app --> db[(Database)]")
    assert [node["label"] for node in flow["nodes"]] == ["User", "Web app", "Database"]
    assert flow["nodes"][2]["shape"] == "cylinder"
    assert flow["edges"][0]["label"] == "opens"
    sequence = parse_sequence("sequenceDiagram\n    actor U as User\n    participant A as API\n    U->>A: Login")
    assert sequence["edges"][0]["label"] == "Login"
    erd = parse_erd("erDiagram\n    USER ||--o{ ORDER : places\n    USER {\n        int id PK\n        string email\n    }")
    user = next(node for node in erd["nodes"] if node["id"] == "USER")
    assert user["columns"][0]["key"] == "PK"
    assert erd["edges"][0]["to"] == "ORDER"
    c4 = parse_c4('C4Context\n    Person(user, "Student", "Plans a project")\n    System(app, "Arch AI", "")\n    Rel(user, app, "Uses")')
    assert c4["nodes"][0]["shape"] == "person"
    assert c4["edges"][0]["label"] == "Uses"
    again = parse_flowchart(graph_to_mermaid(flow))
    assert [node["label"] for node in again["nodes"]] == ["User", "Web app", "Database"]
    graph, mermaid = graph_from_ai(
        {"kind": "flowchart", "nodes": [{"id": "a", "label": "App"}], "edges": []},
        "flowchart",
    )
    assert graph["nodes"][0]["label"] == "App"
    assert "App" in mermaid
