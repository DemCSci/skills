#!/usr/bin/env python3
"""
Generate an editable draw.io XML document from a normalized flow spec.

The script intentionally accepts a compact JSON schema so an agent can focus on
code understanding while delegating the final XML generation to deterministic
logic.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import uuid
from collections import defaultdict, deque
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET


DEFAULT_SPACING = {
    "margin_x": 40,
    "margin_y": 40,
    "level": 120,
    "node": 60,
}

DEFAULT_PAGE = {
    "direction": "TB",
    "name": "Page-1",
}


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip()).strip("-").lower()
    return slug or "page"


def normalize_label(value: str) -> str:
    text = value.replace("<br>", "\n").replace("<br/>", "\n").replace("<br />", "\n")
    text = re.sub(r"\r\n?", "\n", text)
    return text.strip()


@dataclass
class Node:
    raw: dict[str, Any]
    node_id: str
    label: str
    node_type: str
    width: float
    height: float
    x: float | None
    y: float | None
    level: int | None
    order: int | None


@dataclass
class Edge:
    raw: dict[str, Any]
    source: str
    target: str
    label: str
    kind: str
    style: str
    waypoints: list[list[float]]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build draw.io XML from JSON spec.")
    parser.add_argument(
        "--spec",
        default="-",
        help="Path to JSON spec file, or - to read from stdin.",
    )
    parser.add_argument(
        "--output",
        default="-",
        help="Path to output .drawio/.xml file, or - to print to stdout.",
    )
    parser.add_argument(
        "--pretty",
        action="store_true",
        help="Pretty-print the output XML.",
    )
    return parser.parse_args()


def load_json(path: str) -> dict[str, Any]:
    if path == "-":
        content = sys.stdin.read()
    else:
        content = Path(path).read_text()
    data = json.loads(content)
    if not isinstance(data, dict):
        raise ValueError("Top-level spec must be a JSON object.")
    return data


def default_dimensions(node_type: str, label: str) -> tuple[float, float]:
    normalized = normalize_label(label)
    lines = normalized.split("\n") if normalized else [""]
    longest = max(len(line) for line in lines)
    base_width = {
        "start": 90,
        "end": 90,
        "terminator": 110,
        "process": 150,
        "decision": 170,
        "loop": 170,
        "subprocess": 180,
        "io": 170,
        "exception": 170,
        "note": 180,
    }.get(node_type, 150)
    width = max(base_width, min(320, 8.5 * longest + 42))

    if node_type in {"decision", "loop"}:
        height = max(100, 30 * len(lines) + 40)
    elif node_type in {"start", "end"}:
        height = max(56, 24 * len(lines) + 20)
    else:
        height = max(64, 26 * len(lines) + 22)
    return float(width), float(height)


def parse_nodes(page: dict[str, Any]) -> list[Node]:
    raw_nodes = page.get("nodes")
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise ValueError("Each page must contain a non-empty 'nodes' list.")

    nodes: list[Node] = []
    seen: set[str] = set()
    for raw in raw_nodes:
        if not isinstance(raw, dict):
            raise ValueError("Each node must be an object.")
        node_id = str(raw.get("id", "")).strip()
        if not node_id:
            raise ValueError("Each node must have a non-empty 'id'.")
        if node_id in seen:
            raise ValueError(f"Duplicate node id: {node_id}")
        seen.add(node_id)
        label = str(raw.get("label", node_id))
        node_type = str(raw.get("type", "process")).strip().lower() or "process"
        width, height = default_dimensions(node_type, label)
        width = float(raw.get("width", width))
        height = float(raw.get("height", height))
        x = float(raw["x"]) if "x" in raw else None
        y = float(raw["y"]) if "y" in raw else None
        level = int(raw["level"]) if "level" in raw else None
        order = int(raw["order"]) if "order" in raw else None
        nodes.append(
            Node(
                raw=raw,
                node_id=node_id,
                label=label,
                node_type=node_type,
                width=width,
                height=height,
                x=x,
                y=y,
                level=level,
                order=order,
            )
        )
    return nodes


def parse_edges(page: dict[str, Any], nodes: list[Node]) -> list[Edge]:
    raw_edges = page.get("edges", [])
    if not isinstance(raw_edges, list):
        raise ValueError("'edges' must be a list when present.")

    node_ids = {node.node_id for node in nodes}
    edges: list[Edge] = []
    for raw in raw_edges:
        if not isinstance(raw, dict):
            raise ValueError("Each edge must be an object.")
        source = str(raw.get("from", "")).strip()
        target = str(raw.get("to", "")).strip()
        if not source or not target:
            raise ValueError("Each edge must have 'from' and 'to'.")
        if source not in node_ids or target not in node_ids:
            raise ValueError(f"Edge references unknown node: {source} -> {target}")
        kind = str(raw.get("kind", "normal")).strip().lower() or "normal"
        style = str(raw.get("style", "orthogonal")).strip().lower() or "orthogonal"
        label = str(raw.get("label", "")).strip()
        raw_waypoints = raw.get("waypoints", [])
        if raw_waypoints and not isinstance(raw_waypoints, list):
            raise ValueError("'waypoints' must be a list of [x, y] pairs.")
        waypoints: list[list[float]] = []
        for point in raw_waypoints:
            if not isinstance(point, list) or len(point) != 2:
                raise ValueError("Each waypoint must be a two-item list [x, y].")
            waypoints.append([float(point[0]), float(point[1])])
        edges.append(
            Edge(
                raw=raw,
                source=source,
                target=target,
                label=label,
                kind=kind,
                style=style,
                waypoints=waypoints,
            )
        )
    return edges


def normalize_pages(spec: dict[str, Any]) -> list[dict[str, Any]]:
    if isinstance(spec.get("pages"), list) and spec["pages"]:
        pages = [deepcopy(page) for page in spec["pages"]]
        for index, page in enumerate(pages):
            if not isinstance(page, dict):
                raise ValueError("Each page must be an object.")
            if "name" not in page:
                page["name"] = f"Page-{index + 1}"
        return pages
    page = deepcopy(spec)
    page.setdefault("name", spec.get("name", "Page-1"))
    return [page]


def get_spacing(page: dict[str, Any]) -> dict[str, float]:
    spacing = dict(DEFAULT_SPACING)
    raw = page.get("spacing", {})
    if raw:
        if not isinstance(raw, dict):
            raise ValueError("'spacing' must be an object when present.")
        for key in spacing:
            if key in raw:
                spacing[key] = float(raw[key])
    return spacing


def topo_levels(nodes: list[Node], edges: list[Edge]) -> tuple[dict[str, int], dict[str, int]]:
    node_order = {node.node_id: index for index, node in enumerate(nodes)}
    forward_edges = [edge for edge in edges if edge.kind != "back"]

    indegree = {node.node_id: 0 for node in nodes}
    outgoing: dict[str, list[str]] = defaultdict(list)
    incoming: dict[str, list[str]] = defaultdict(list)
    for edge in forward_edges:
        outgoing[edge.source].append(edge.target)
        incoming[edge.target].append(edge.source)
        indegree[edge.target] += 1

    queue = deque(sorted([node.node_id for node in nodes if indegree[node.node_id] == 0], key=node_order.get))
    topo: list[str] = []
    while queue:
        node_id = queue.popleft()
        topo.append(node_id)
        for target in sorted(outgoing[node_id], key=node_order.get):
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)

    missing = [node.node_id for node in nodes if node.node_id not in topo]
    topo.extend(sorted(missing, key=node_order.get))

    levels: dict[str, int] = {}
    for node in nodes:
        if node.level is not None:
            levels[node.node_id] = node.level
        else:
            levels[node.node_id] = 0

    for node_id in topo:
        base_level = levels.get(node_id, 0)
        for target in outgoing[node_id]:
            if any(node.node_id == target and node.level is not None for node in nodes):
                continue
            levels[target] = max(levels.get(target, 0), base_level + 1)

    return levels, node_order


def reorder_levels(
    level_groups: dict[int, list[str]],
    levels: dict[str, int],
    edges: list[Edge],
    node_order: dict[str, int],
) -> None:
    parents: dict[str, list[str]] = defaultdict(list)
    children: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        if edge.kind == "back":
            continue
        parents[edge.target].append(edge.source)
        children[edge.source].append(edge.target)

    def sort_group(level: int, related: dict[str, list[str]], reverse: bool = False) -> None:
        group = level_groups.get(level, [])
        if len(group) < 2:
            return

        position_map = {}
        for candidate_level, candidate_group in level_groups.items():
            for index, node_id in enumerate(candidate_group):
                position_map[node_id] = index

        def barycenter(node_id: str) -> tuple[float, int]:
            neighbors = [n for n in related[node_id] if n in position_map]
            if not neighbors:
                return (math.inf, node_order[node_id])
            avg = sum(position_map[n] for n in neighbors) / len(neighbors)
            return (avg, node_order[node_id])

        group.sort(key=barycenter, reverse=reverse)

    if not level_groups:
        return
    max_level = max(level_groups)
    for level in range(1, max_level + 1):
        sort_group(level, parents)
    for level in range(max_level - 1, -1, -1):
        sort_group(level, children)


def compute_positions(nodes: list[Node], edges: list[Edge], direction: str, spacing: dict[str, float]) -> dict[str, tuple[float, float]]:
    levels, node_order = topo_levels(nodes, edges)
    level_groups: dict[int, list[str]] = defaultdict(list)
    manual = {node.node_id: node for node in nodes if node.level is not None or node.order is not None}

    for node in nodes:
        level_groups[levels[node.node_id]].append(node.node_id)

    for level, group in level_groups.items():
        group.sort(
            key=lambda node_id: (
                manual[node_id].order if node_id in manual and manual[node_id].order is not None else math.inf,
                node_order[node_id],
            )
        )
    reorder_levels(level_groups, levels, edges, node_order)

    node_by_id = {node.node_id: node for node in nodes}
    margin_x = spacing["margin_x"]
    margin_y = spacing["margin_y"]
    level_gap = spacing["level"]
    node_gap = spacing["node"]

    total_span_by_level: dict[int, float] = {}
    max_span = 0.0
    for level, group in level_groups.items():
        sizes = [
            node_by_id[node_id].width if direction == "TB" else node_by_id[node_id].height
            for node_id in group
        ]
        total = sum(sizes) + max(0, len(group) - 1) * node_gap
        total_span_by_level[level] = total
        max_span = max(max_span, total)

    positions: dict[str, tuple[float, float]] = {}
    level_offsets: dict[int, float] = {}
    current_axis = margin_y if direction == "TB" else margin_x
    for level in sorted(level_groups):
        group = level_groups[level]
        max_size = max(
            node_by_id[node_id].height if direction == "TB" else node_by_id[node_id].width
            for node_id in group
        )
        level_offsets[level] = current_axis
        current_axis += max_size + level_gap

    for level in sorted(level_groups):
        group = level_groups[level]
        cross_axis = margin_x + (max_span - total_span_by_level[level]) / 2 if direction == "TB" else margin_y + (max_span - total_span_by_level[level]) / 2
        main_axis = level_offsets[level]
        for node_id in group:
            node = node_by_id[node_id]
            auto_x = cross_axis if direction == "TB" else main_axis
            auto_y = main_axis if direction == "TB" else cross_axis
            x = node.x if node.x is not None else auto_x
            y = node.y if node.y is not None else auto_y
            positions[node_id] = (x, y)
            if direction == "TB":
                cross_axis += node.width + node_gap
            else:
                cross_axis += node.height + node_gap
    return positions


def node_style(node_type: str) -> str:
    common = (
        "whiteSpace=wrap;html=1;align=center;verticalAlign=middle;"
        "fontSize=13;fontFamily=Helvetica;spacing=10;"
    )
    styles = {
        "start": "ellipse;fillColor=#D1FAE5;strokeColor=#059669;",
        "end": "ellipse;fillColor=#FEE2E2;strokeColor=#DC2626;",
        "terminator": "rounded=1;arcSize=20;fillColor=#FEE2E2;strokeColor=#DC2626;",
        "process": "rounded=1;arcSize=12;fillColor=#F9FAFB;strokeColor=#1F2937;",
        "decision": "rhombus;fillColor=#FEF3C7;strokeColor=#D97706;",
        "loop": "rhombus;fillColor=#FDE68A;strokeColor=#B45309;",
        "subprocess": "rounded=1;arcSize=12;fillColor=#DBEAFE;strokeColor=#2563EB;strokeWidth=2;",
        "io": "shape=parallelogram;perimeter=parallelogramPerimeter;fillColor=#E0F2FE;strokeColor=#0284C7;",
        "exception": "rounded=1;arcSize=12;fillColor=#FEE2E2;strokeColor=#B91C1C;dashed=1;",
        "note": "shape=note;fillColor=#FEFCE8;strokeColor=#CA8A04;align=left;",
    }
    return common + styles.get(node_type, styles["process"])


def edge_style(edge: Edge, direction: str) -> str:
    if edge.style == "straight":
        style = "edgeStyle=none;rounded=0;"
    elif edge.style == "elbow":
        elbow = "vertical" if direction == "TB" else "horizontal"
        style = f"edgeStyle=elbowEdgeStyle;elbow={elbow};rounded=0;"
    else:
        style = "edgeStyle=orthogonalEdgeStyle;rounded=0;orthogonalLoop=1;jettySize=auto;"

    common = "html=1;endArrow=block;endFill=1;strokeWidth=1.4;"
    if edge.kind == "back":
        common += "dashed=1;strokeColor=#6B7280;"
    elif edge.kind == "error":
        common += "strokeColor=#B91C1C;"
    elif edge.kind == "yes":
        common += "strokeColor=#047857;"
    elif edge.kind == "no":
        common += "strokeColor=#B45309;"
    else:
        common += "strokeColor=#4B5563;"
    return style + common


def add_geometry(parent: ET.Element, x: float, y: float, width: float, height: float) -> None:
    ET.SubElement(
        parent,
        "mxGeometry",
        {
            "x": f"{x:.1f}",
            "y": f"{y:.1f}",
            "width": f"{width:.1f}",
            "height": f"{height:.1f}",
            "as": "geometry",
        },
    )


def build_page(page: dict[str, Any], page_index: int) -> ET.Element:
    page_spec = dict(DEFAULT_PAGE)
    page_spec.update(page)
    direction = str(page_spec.get("direction", "TB")).upper()
    if direction not in {"TB", "LR"}:
        raise ValueError(f"Unsupported direction: {direction}")

    nodes = parse_nodes(page_spec)
    edges = parse_edges(page_spec, nodes)
    spacing = get_spacing(page_spec)
    positions = compute_positions(nodes, edges, direction, spacing)

    diagram = ET.Element(
        "diagram",
        {
            "id": page_spec.get("id", f"{slugify(page_spec['name'])}-{page_index}-{uuid.uuid4().hex[:8]}"),
            "name": str(page_spec["name"]),
        },
    )
    model = ET.SubElement(
        diagram,
        "mxGraphModel",
        {
            "dx": "1200",
            "dy": "900",
            "grid": "1",
            "gridSize": "10",
            "guides": "1",
            "tooltips": "1",
            "connect": "1",
            "arrows": "1",
            "fold": "1",
            "page": "1",
            "pageScale": "1",
            "pageWidth": "1654",
            "pageHeight": "1169",
            "math": "0",
            "shadow": "0",
        },
    )
    root = ET.SubElement(model, "root")
    ET.SubElement(root, "mxCell", {"id": "0"})
    ET.SubElement(root, "mxCell", {"id": "1", "parent": "0"})

    cell_id_map: dict[str, str] = {}
    for index, node in enumerate(nodes, start=2):
        cell_id = f"n{page_index}_{index}"
        cell_id_map[node.node_id] = cell_id
        x, y = positions[node.node_id]
        cell = ET.SubElement(
            root,
            "mxCell",
            {
                "id": cell_id,
                "value": node.label,
                "style": node_style(node.node_type),
                "vertex": "1",
                "parent": "1",
            },
        )
        add_geometry(cell, x, y, node.width, node.height)

    for index, edge in enumerate(edges, start=1):
        cell = ET.SubElement(
            root,
            "mxCell",
            {
                "id": f"e{page_index}_{index}",
                "value": edge.label,
                "style": edge_style(edge, direction),
                "edge": "1",
                "parent": "1",
                "source": cell_id_map[edge.source],
                "target": cell_id_map[edge.target],
            },
        )
        geometry = ET.SubElement(cell, "mxGeometry", {"relative": "1", "as": "geometry"})
        if edge.waypoints:
            array = ET.SubElement(geometry, "Array", {"as": "points"})
            for point in edge.waypoints:
                ET.SubElement(
                    array,
                    "mxPoint",
                    {
                        "x": f"{float(point[0]):.1f}",
                        "y": f"{float(point[1]):.1f}",
                    },
                )

    return diagram


def indent_xml(element: ET.Element, level: int = 0) -> None:
    indent = "\n" + level * "  "
    if len(element):
        if not element.text or not element.text.strip():
            element.text = indent + "  "
        for child in element:
            indent_xml(child, level + 1)
        if not element[-1].tail or not element[-1].tail.strip():
            element[-1].tail = indent
    if level and (not element.tail or not element.tail.strip()):
        element.tail = indent


def build_document(spec: dict[str, Any]) -> ET.Element:
    pages = normalize_pages(spec)
    mxfile = ET.Element(
        "mxfile",
        {
            "host": "app.diagrams.net",
            "modified": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "agent": "Codex code-flow-drawio",
            "version": "24.7.17",
            "compressed": "false",
        },
    )
    for index, page in enumerate(pages, start=1):
        mxfile.append(build_page(page, index))
    return mxfile


def main() -> int:
    args = parse_args()
    spec = load_json(args.spec)
    document = build_document(spec)
    if args.pretty:
        indent_xml(document)
    xml_bytes = ET.tostring(document, encoding="utf-8", xml_declaration=True)
    xml_text = xml_bytes.decode("utf-8")

    if args.output == "-":
        sys.stdout.write(xml_text)
        if not xml_text.endswith("\n"):
            sys.stdout.write("\n")
    else:
        output_path = Path(args.output)
        output_path.write_text(xml_text)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # pragma: no cover
        print(f"[ERROR] {exc}", file=sys.stderr)
        raise SystemExit(1)
