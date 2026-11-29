"""Editable diagram canvas for flowcharts, C4 views, ERDs, and sequences."""

from __future__ import annotations

import tkinter as tk

import customtkinter as ctk

from arch_ai.diagrams import add_node

CANVAS_BG = "#10151c"
NODE_FILL = "#243044"
NODE_HEAD = "#314864"
SELECTED = "#8eb6ff"
EDGE = "#a9bad0"
TEXT = "#e8eef7"
MUTED = "#9aabbf"


class DiagramBoard(ctk.CTkFrame):
    def __init__(self, master, on_change=None):
        super().__init__(master, fg_color=CANVAS_BG, corner_radius=12)
        self.on_change = on_change
        self.graph = {"kind": "flowchart", "direction": "TD", "nodes": [], "edges": []}
        self.selected: str | None = None
        self.connect_mode = False
        self.connect_from: str | None = None
        self._drag: dict | None = None
        self._drag_dx = 0.0
        self._drag_dy = 0.0
        self._silent = False

        tools = ctk.CTkFrame(self, fg_color="transparent")
        tools.pack(fill="x", padx=8, pady=(8, 0))
        self.label_entry = ctk.CTkEntry(tools, placeholder_text="Box label", width=180)
        self.label_entry.pack(side="left", padx=(0, 6))
        self.shape_menu = ctk.CTkOptionMenu(
            tools,
            values=["rect", "rounded", "diamond", "cylinder", "person", "circle"],
            width=110,
        )
        self.shape_menu.set("rect")
        self.shape_menu.pack(side="left", padx=3)
        ctk.CTkButton(tools, text="Add box", width=90, command=self._add).pack(side="left", padx=3)
        self.connect_button = ctk.CTkButton(tools, text="Connect", width=90, command=self._toggle_connect)
        self.connect_button.pack(side="left", padx=3)
        ctk.CTkButton(tools, text="Rename", width=80, command=self._rename).pack(side="left", padx=3)
        ctk.CTkButton(tools, text="Use shape", width=90, command=self._apply_shape).pack(side="left", padx=3)
        ctk.CTkButton(tools, text="Add field", width=90, command=self._add_field).pack(side="left", padx=3)
        ctk.CTkButton(tools, text="Delete", width=80, fg_color="#8c3a42", hover_color="#a34851", command=self._delete).pack(side="left", padx=3)

        links = ctk.CTkFrame(self, fg_color="transparent")
        links.pack(fill="x", padx=8, pady=(4, 4))
        self.link_entry = ctk.CTkEntry(links, placeholder_text="Link label (optional)", width=220)
        self.link_entry.pack(side="left", padx=(0, 8))
        self.hint = ctk.CTkLabel(links, text="Drag a box to move it. Double-click to rename.", text_color=MUTED)
        self.hint.pack(side="left", padx=4)

        body = tk.Frame(self, bg=CANVAS_BG)
        body.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.canvas = tk.Canvas(body, bg=CANVAS_BG, highlightthickness=0, xscrollcommand=lambda *args: self.hbar.set(*args), yscrollcommand=lambda *args: self.vbar.set(*args))
        self.vbar = tk.Scrollbar(body, orient="vertical", command=self.canvas.yview)
        self.hbar = tk.Scrollbar(body, orient="horizontal", command=self.canvas.xview)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vbar.grid(row=0, column=1, sticky="ns")
        self.hbar.grid(row=1, column=0, sticky="ew")
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=1)
        self.canvas.bind("<Button-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._motion)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<Double-Button-1>", self._double)
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Delete>", lambda _event: self._delete())

    def set_graph(self, graph: dict) -> None:
        self._silent = True
        self.graph = graph
        self.selected = None
        self.connect_mode = False
        self.connect_from = None
        self._drag = None
        self.connect_button.configure(text="Connect", fg_color=["#3B8ED0", "#1F6AA5"])
        self.hint.configure(text="Drag a box to move it. Double-click to rename.")
        self.redraw()
        self._silent = False

    def get_graph(self) -> dict:
        return self.graph

    def redraw(self) -> None:
        self.canvas.delete("all")
        nodes = self.graph.get("nodes") or []
        max_x, max_y = 900, 640
        for node in nodes:
            max_x = max(max_x, node.get("x", 0) + node.get("w", 160) + 120)
            max_y = max(max_y, node.get("y", 0) + node.get("h", 70) + 160)
        if self.graph.get("kind") == "sequence":
            max_y = max(max_y, 180 + len(self.graph.get("edges") or []) * 58)
        self.canvas.create_rectangle(0, 0, max_x, max_y, outline="", fill=CANVAS_BG)
        if self.graph.get("kind") == "sequence":
            self._draw_sequence()
        else:
            self._draw_graph()
        self.canvas.configure(scrollregion=(0, 0, max_x, max_y))

    def _draw_graph(self) -> None:
        lookup = {node["id"]: node for node in self.graph["nodes"]}
        for edge in self.graph["edges"]:
            source = lookup.get(edge["from"])
            target = lookup.get(edge["to"])
            if not source or not target:
                continue
            x1, y1, x2, y2 = _edge_points(source, target)
            self.canvas.create_line(x1, y1, x2, y2, fill=EDGE, width=2, arrow=tk.LAST, arrowshape=(12, 14, 5))
            if edge.get("label"):
                self.canvas.create_text((x1 + x2) / 2, (y1 + y2) / 2 - 10, text=edge["label"], fill=MUTED, font=("Segoe UI", 9))
        for node in self.graph["nodes"]:
            self._draw_node(node)

    def _draw_sequence(self) -> None:
        lookup = {node["id"]: node for node in self.graph["nodes"]}
        bottom = 150 + max(1, len(self.graph["edges"])) * 58
        for node in self.graph["nodes"]:
            cx = node["x"] + node["w"] / 2
            self.canvas.create_line(cx, node["y"] + node["h"], cx, bottom, fill="#3d4d63", dash=(4, 4))
            self._draw_node(node)
        for index, edge in enumerate(self.graph["edges"]):
            source = lookup.get(edge["from"])
            target = lookup.get(edge["to"])
            if not source or not target:
                continue
            y = 120 + index * 58
            x1 = source["x"] + source["w"] / 2
            x2 = target["x"] + target["w"] / 2
            self.canvas.create_line(x1, y, x2, y, fill=EDGE, width=2, arrow=tk.LAST, arrowshape=(12, 14, 5))
            if edge.get("label"):
                self.canvas.create_text((x1 + x2) / 2, y - 12, text=edge["label"], fill=TEXT, font=("Segoe UI", 9))

    def _draw_node(self, node: dict) -> None:
        x, y = node["x"], node["y"]
        w, h = node["w"], node["h"]
        selected = node["id"] == self.selected or node["id"] == self.connect_from
        outline = SELECTED if selected else "#3d516b"
        width = 3 if selected else 1
        shape = node.get("shape")
        if shape == "diamond":
            points = [x + w / 2, y, x + w, y + h / 2, x + w / 2, y + h, x, y + h / 2]
            self.canvas.create_polygon(points, fill=NODE_FILL, outline=outline, width=width)
        elif shape == "cylinder":
            self.canvas.create_oval(x, y, x + w, y + 22, fill=NODE_HEAD, outline=outline, width=width)
            self.canvas.create_rectangle(x, y + 11, x + w, y + h - 11, fill=NODE_FILL, outline=outline, width=width)
            self.canvas.create_oval(x, y + h - 22, x + w, y + h, fill=NODE_FILL, outline=outline, width=width)
        elif shape == "circle" or shape == "person":
            self.canvas.create_oval(x, y, x + w, y + h, fill="#2c4464" if shape == "person" else NODE_FILL, outline=outline, width=width)
        else:
            radius = 16 if shape in {"rounded", "stadium"} else 8
            self._round_rect(x, y, w, h, radius, NODE_FILL, outline, width)
        label = node.get("label") or node["id"]
        if node.get("columns") and shape != "diamond":
            self.canvas.create_rectangle(x, y, x + w, y + 28, fill=NODE_HEAD, outline="")
            self.canvas.create_text(x + 10, y + 14, text=label, fill=TEXT, anchor="w", font=("Segoe UI", 10, "bold"))
            for index, column in enumerate(node["columns"][:8]):
                key = f" {column['key']}" if column.get("key") else ""
                self.canvas.create_text(
                    x + 10,
                    y + 42 + index * 18,
                    text=f"{column.get('name', 'field')}: {column.get('type', 'string')}{key}",
                    fill=MUTED,
                    anchor="w",
                    font=("Segoe UI", 9),
                )
        else:
            self.canvas.create_text(x + w / 2, y + h / 2, text=label, fill=TEXT, font=("Segoe UI", 11), width=w - 16)

    def _round_rect(self, x, y, w, h, radius, fill, outline, width) -> None:
        radius = min(radius, w / 2, h / 2)
        points = [
            x + radius, y, x + w - radius, y, x + w, y, x + w, y + radius,
            x + w, y + h - radius, x + w, y + h, x + w - radius, y + h,
            x + radius, y + h, x, y + h, x, y + h - radius, x, y + radius, x, y,
        ]
        self.canvas.create_polygon(points, smooth=True, fill=fill, outline=outline, width=width)

    def _press(self, event) -> None:
        self.canvas.focus_set()
        x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        node = self._hit(x, y)
        if self.connect_mode:
            if not node:
                return
            if not self.connect_from:
                self.connect_from = node["id"]
                self.selected = node["id"]
                self.hint.configure(text="Now click the box this one connects to.")
                self.redraw()
                return
            if self.connect_from != node["id"]:
                self.graph["edges"].append(
                    {
                        "id": f"e{len(self.graph['edges']) + 1}",
                        "from": self.connect_from,
                        "to": node["id"],
                        "label": self.link_entry.get().strip(),
                    }
                )
            self.connect_from = None
            self.connect_mode = False
            self.connect_button.configure(text="Connect")
            self.hint.configure(text="Connection added. Drag boxes if they overlap.")
            self.redraw()
            self._emit()
            return
        self.selected = node["id"] if node else None
        self._drag = node
        if node:
            self._drag_dx = x - node["x"]
            self._drag_dy = y - node["y"]
        self.redraw()

    def _motion(self, event) -> None:
        if not self._drag or self.connect_mode:
            return
        x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        self._drag["x"] = max(8, x - self._drag_dx)
        self._drag["y"] = max(8, y - self._drag_dy)
        self.redraw()

    def _release(self, _event) -> None:
        if self._drag and not self.connect_mode:
            self._drag = None
            self._emit()
        else:
            self._drag = None

    def _double(self, _event) -> None:
        if self.selected:
            self._rename()

    def _wheel(self, event) -> None:
        self.canvas.yview_scroll(int(-event.delta / 120), "units")

    def _hit(self, x: float, y: float) -> dict | None:
        for node in reversed(self.graph.get("nodes") or []):
            if node["x"] <= x <= node["x"] + node["w"] and node["y"] <= y <= node["y"] + node["h"]:
                return node
        return None

    def _selected_node(self) -> dict | None:
        for node in self.graph.get("nodes") or []:
            if node["id"] == self.selected:
                return node
        return None

    def _add(self) -> None:
        label = self.label_entry.get().strip() or "New step"
        node = add_node(self.graph, label=label, shape=self.shape_menu.get())
        node["w"] = max(150, min(240, 8 * len(label) + 36))
        self.selected = node["id"]
        self.label_entry.delete(0, "end")
        self.redraw()
        self._emit()

    def _toggle_connect(self) -> None:
        self.connect_mode = not self.connect_mode
        self.connect_from = None
        if self.connect_mode:
            self.connect_button.configure(text="Cancel link", fg_color="#8a6a22")
            self.hint.configure(text="Click the first box, then the second.")
        else:
            self.connect_button.configure(text="Connect", fg_color=["#3B8ED0", "#1F6AA5"])
            self.hint.configure(text="Drag a box to move it. Double-click to rename.")
        self.redraw()

    def _rename(self) -> None:
        node = self._selected_node()
        if not node:
            self.hint.configure(text="Select a box first.")
            return
        from tkinter import simpledialog

        value = simpledialog.askstring("Rename", "Box label", initialvalue=node["label"], parent=self)
        if value and value.strip():
            node["label"] = value.strip()
            self.redraw()
            self._emit()

    def _apply_shape(self) -> None:
        node = self._selected_node()
        if not node:
            self.hint.configure(text="Select a box first.")
            return
        node["shape"] = self.shape_menu.get()
        self.redraw()
        self._emit()

    def _add_field(self) -> None:
        node = self._selected_node()
        if not node:
            self.hint.configure(text="Select a table or box first.")
            return
        from tkinter import simpledialog

        value = simpledialog.askstring("Field", "Type name and type, for example: email string", parent=self)
        if not value or not value.strip():
            return
        parts = value.split()
        name = parts[0]
        col_type = parts[1] if len(parts) > 1 else "string"
        key = parts[2].upper() if len(parts) > 2 else ""
        node.setdefault("columns", []).append({"name": name, "type": col_type, "key": key})
        node["h"] = 48 + 20 * max(1, len(node["columns"]))
        if self.graph.get("kind") != "erd":
            self.graph["kind"] = "erd"
        self.redraw()
        self._emit()

    def _delete(self) -> None:
        node = self._selected_node()
        if not node:
            return
        self.graph["nodes"] = [item for item in self.graph["nodes"] if item["id"] != node["id"]]
        self.graph["edges"] = [edge for edge in self.graph["edges"] if edge["from"] != node["id"] and edge["to"] != node["id"]]
        self.selected = None
        self.connect_from = None
        self.redraw()
        self._emit()

    def _emit(self) -> None:
        if not self._silent and self.on_change:
            self.on_change()


def _edge_points(source: dict, target: dict) -> tuple[float, float, float, float]:
    x2, y2 = _border(target, source["x"] + source["w"] / 2, source["y"] + source["h"] / 2)
    x1, y1 = _border(source, x2, y2)
    return x1, y1, x2, y2


def _border(node: dict, toward_x: float, toward_y: float) -> tuple[float, float]:
    cx = node["x"] + node["w"] / 2
    cy = node["y"] + node["h"] / 2
    dx = toward_x - cx
    dy = toward_y - cy
    if abs(dx) < 0.1 and abs(dy) < 0.1:
        return cx, cy
    scale_x = (node["w"] / 2) / abs(dx) if dx else 1e9
    scale_y = (node["h"] / 2) / abs(dy) if dy else 1e9
    scale = min(scale_x, scale_y)
    return cx + dx * scale, cy + dy * scale
