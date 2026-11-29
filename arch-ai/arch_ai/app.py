"""Desktop workspace for the first stage of an engineering project."""

from __future__ import annotations

import threading
import tkinter as tk
from datetime import date
from tkinter import filedialog, messagebox, simpledialog

import customtkinter as ctk

from arch_ai.ai import Gemini, OutOfTokens
from arch_ai.canvas import DiagramBoard
from arch_ai.config import (
    DB_PATH,
    DOC_KINDS,
    copy_downloads_key,
    key_source,
    load_model,
    save_api_key,
    save_model,
)
from arch_ai.db import Store
from arch_ai.diagrams import dumps_graph, empty_graph, graph_from_ai, graph_to_mermaid, loads_graph, parse_mermaid

SIDE = "#121922"
PANEL = "#182230"
CARD = "#1e2b3a"
TEXT = "#e8eef7"
MUTED = "#93a4b8"
DANGER = "#8c3a42"
DANGER_HOVER = "#a34851"
NAV = (
    ("overview", "Overview"),
    ("documents", "Documents"),
    ("diagrams", "Diagrams"),
    ("team", "Team"),
    ("work", "Work"),
    ("attendance", "Attendance"),
)
PRIORITIES = ("high", "medium", "low")
STATUSES = ("todo", "doing", "done")
ATTENDANCE = ("present", "absent", "late", "leave")
DOC_LABELS = {kind: title for kind, title in DOC_KINDS}


class ArchApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        copy_downloads_key()
        self.store = Store(DB_PATH)
        self.gemini = Gemini()
        self.project_id: int | None = None
        self.diagram_id: int | None = None
        self.doc_kind = DOC_KINDS[0][0]
        self._busy = False
        self._suspend = False
        self._project_ids: list[int] = []
        self._diagram_ids: list[int] = []
        self._member_ids: list[int] = []
        self._attendance_choice: dict[int, tk.StringVar] = {}

        self.title("Arch AI")
        self.geometry("1280x800")
        self.minsize(1080, 680)
        self.configure(fg_color=SIDE)
        self.protocol("WM_DELETE_WINDOW", self._close)

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._build_sidebar()
        self._build_main()
        self._refresh_projects()
        self._set_status("Create a project, or select one, to start planning.")

    def _build_sidebar(self) -> None:
        side = ctk.CTkFrame(self, width=250, fg_color=SIDE, corner_radius=0)
        side.grid(row=0, column=0, sticky="nsew")
        side.grid_propagate(False)
        ctk.CTkLabel(side, text="Arch AI", font=ctk.CTkFont(size=22, weight="bold"), text_color=TEXT).pack(
            anchor="w", padx=16, pady=(18, 2)
        )
        ctk.CTkLabel(side, text="Pre-engineering workspace", text_color=MUTED).pack(anchor="w", padx=16, pady=(0, 12))

        self.project_list = tk.Listbox(
            side,
            height=8,
            bg=CARD,
            fg=TEXT,
            selectbackground="#2f6fed",
            selectforeground=TEXT,
            highlightthickness=0,
            borderwidth=0,
            activestyle="none",
            font=("Segoe UI", 11),
        )
        self.project_list.pack(fill="x", padx=12, pady=(0, 8))
        self.project_list.bind("<<ListboxSelect>>", self._on_project_select)

        row = ctk.CTkFrame(side, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=(0, 12))
        ctk.CTkButton(row, text="New", width=70, command=self._new_project).pack(side="left", padx=(0, 6))
        ctk.CTkButton(row, text="Rename", width=80, fg_color=CARD, command=self._rename_project).pack(side="left", padx=(0, 6))
        ctk.CTkButton(row, text="Delete", width=70, fg_color=DANGER, hover_color=DANGER_HOVER, command=self._delete_project).pack(side="left")

        self.nav_buttons: dict[str, ctk.CTkButton] = {}
        for key, label in NAV:
            button = ctk.CTkButton(side, text=label, anchor="w", fg_color="transparent", command=lambda name=key: self._show(name))
            button.pack(fill="x", padx=12, pady=3)
            self.nav_buttons[key] = button
        ctk.CTkButton(side, text="Settings", anchor="w", fg_color="transparent", command=self._open_settings).pack(
            side="bottom", fill="x", padx=12, pady=16
        )

    def _build_main(self) -> None:
        main = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=0)
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_rowconfigure(1, weight=1)
        main.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(main, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 6))
        self.heading = ctk.CTkLabel(header, text="No project open", font=ctk.CTkFont(size=20, weight="bold"), text_color=TEXT)
        self.heading.pack(side="left")

        self.stack = ctk.CTkFrame(main, fg_color="transparent")
        self.stack.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 8))
        self.stack.grid_rowconfigure(0, weight=1)
        self.stack.grid_columnconfigure(0, weight=1)

        self.views = {
            "overview": self._overview_view(),
            "documents": self._documents_view(),
            "diagrams": self._diagrams_view(),
            "team": self._team_view(),
            "work": self._work_view(),
            "attendance": self._attendance_view(),
        }
        for view in self.views.values():
            view.grid(row=0, column=0, sticky="nsew")

        self.status = ctk.CTkLabel(main, text="", anchor="w", text_color=MUTED)
        self.status.grid(row=2, column=0, sticky="ew", padx=18, pady=(0, 10))
        self._show("overview")

    def _overview_view(self) -> ctk.CTkFrame:
        frame = ctk.CTkScrollableFrame(self.stack, fg_color="transparent")
        self.summary = ctk.CTkTextbox(frame, height=110)
        self.summary.pack(fill="x", pady=(0, 8))
        ctk.CTkButton(frame, text="Save summary", width=140, command=self._save_summary).pack(anchor="w", pady=(0, 12))
        self.counts_label = ctk.CTkLabel(frame, text="", text_color=MUTED, justify="left", anchor="w")
        self.counts_label.pack(anchor="w", pady=(0, 14))
        ctk.CTkLabel(frame, text="Describe the project. Gemini drafts the brief, architecture, diagram, roles, and first tasks.", text_color=MUTED, wraplength=760, justify="left").pack(anchor="w")
        self.idea = ctk.CTkTextbox(frame, height=140)
        self.idea.pack(fill="x", pady=8)
        ctk.CTkButton(frame, text="Generate first plan", command=self._generate_plan).pack(anchor="w")
        return frame

    def _documents_view(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self.stack, fg_color="transparent")
        frame.grid_rowconfigure(2, weight=1)
        frame.grid_columnconfigure(0, weight=1)
        bar = ctk.CTkFrame(frame, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.doc_menu = ctk.CTkOptionMenu(bar, values=[title for _kind, title in DOC_KINDS], command=self._on_doc_kind, width=220)
        self.doc_menu.set(DOC_KINDS[0][1])
        self.doc_menu.pack(side="left", padx=(0, 8))
        ctk.CTkButton(bar, text="Save", width=80, command=self._save_document).pack(side="left", padx=4)
        ctk.CTkButton(bar, text="Draft with Gemini", command=self._draft_document).pack(side="left", padx=4)
        ctk.CTkButton(bar, text="Revise with Gemini", command=self._refine_document).pack(side="left", padx=4)
        self.doc_instruction = ctk.CTkEntry(frame, placeholder_text="Extra instruction for Gemini, optional")
        self.doc_instruction.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self.doc_body = ctk.CTkTextbox(frame)
        self.doc_body.grid(row=2, column=0, sticky="nsew")
        return frame

    def _diagrams_view(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self.stack, fg_color="transparent")
        frame.grid_rowconfigure(1, weight=1)
        frame.grid_columnconfigure(0, weight=1)
        bar = ctk.CTkFrame(frame, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.diagram_list = tk.Listbox(
            bar, height=4, width=28, bg=CARD, fg=TEXT, selectbackground="#2f6fed", selectforeground=TEXT,
            highlightthickness=0, borderwidth=0, activestyle="none", font=("Segoe UI", 10),
        )
        self.diagram_list.pack(side="left", padx=(0, 8))
        self.diagram_list.bind("<<ListboxSelect>>", self._on_diagram_select)
        fields = ctk.CTkFrame(bar, fg_color="transparent")
        fields.pack(side="left", fill="both", expand=True)
        top = ctk.CTkFrame(fields, fg_color="transparent")
        top.pack(fill="x")
        self.diagram_name = ctk.CTkEntry(top, placeholder_text="Diagram name", width=220)
        self.diagram_name.pack(side="left", padx=(0, 6))
        self.diagram_kind = ctk.CTkOptionMenu(top, values=["flowchart", "c4", "erd", "sequence"], width=130, command=self._on_diagram_kind)
        self.diagram_kind.set("flowchart")
        self.diagram_kind.pack(side="left", padx=4)
        ctk.CTkButton(top, text="New", width=70, command=self._new_diagram).pack(side="left", padx=4)
        ctk.CTkButton(top, text="Save", width=70, command=self._save_diagram).pack(side="left", padx=4)
        ctk.CTkButton(top, text="Delete", width=70, fg_color=DANGER, hover_color=DANGER_HOVER, command=self._delete_diagram).pack(side="left", padx=4)
        ctk.CTkButton(top, text="Export mermaid", width=120, fg_color=CARD, command=self._export_mermaid).pack(side="left", padx=4)
        bottom = ctk.CTkFrame(fields, fg_color="transparent")
        bottom.pack(fill="x", pady=(6, 0))
        self.diagram_instruction = ctk.CTkEntry(bottom, placeholder_text="What should this diagram show?")
        self.diagram_instruction.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(bottom, text="Generate", width=110, command=self._generate_diagram).pack(side="left")

        body = ctk.CTkFrame(frame, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew")
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=1)
        self.board = DiagramBoard(body, on_change=self._diagram_changed)
        self.board.grid(row=0, column=0, sticky="nsew")
        mermaid_bar = ctk.CTkFrame(body, fg_color="transparent")
        mermaid_bar.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        ctk.CTkButton(mermaid_bar, text="Show mermaid", width=120, fg_color=CARD, command=self._toggle_mermaid).pack(side="left")
        ctk.CTkButton(mermaid_bar, text="Apply mermaid", width=120, command=self._apply_mermaid).pack(side="left", padx=6)
        self.mermaid_box = ctk.CTkTextbox(body, height=120)
        self._mermaid_visible = False
        return frame

    def _team_view(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self.stack, fg_color="transparent")
        frame.grid_rowconfigure(2, weight=1)
        frame.grid_columnconfigure(0, weight=1)
        form = ctk.CTkFrame(frame, fg_color="transparent")
        form.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.member_name = ctk.CTkEntry(form, placeholder_text="Name", width=180)
        self.member_role = ctk.CTkEntry(form, placeholder_text="Role", width=160)
        self.member_email = ctk.CTkEntry(form, placeholder_text="Email", width=200)
        self.member_notes = ctk.CTkEntry(form, placeholder_text="Notes", width=200)
        for widget in (self.member_name, self.member_role, self.member_email, self.member_notes):
            widget.pack(side="left", padx=(0, 6))
        actions = ctk.CTkFrame(frame, fg_color="transparent")
        actions.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkButton(actions, text="Add teammate", width=130, command=self._add_member).pack(side="left", padx=(0, 6))
        ctk.CTkButton(actions, text="Update selected", width=140, fg_color=CARD, command=self._update_member).pack(side="left", padx=(0, 6))
        ctk.CTkButton(actions, text="Remove selected", width=140, fg_color=DANGER, hover_color=DANGER_HOVER, command=self._remove_member).pack(side="left", padx=(0, 6))
        ctk.CTkButton(actions, text="Suggest roles", width=130, command=self._suggest_roles).pack(side="left")
        self.member_list = tk.Listbox(
            frame, bg=CARD, fg=TEXT, selectbackground="#2f6fed", selectforeground=TEXT,
            highlightthickness=0, borderwidth=0, activestyle="none", font=("Segoe UI", 11),
        )
        self.member_list.grid(row=2, column=0, sticky="nsew")
        self.member_list.bind("<<ListboxSelect>>", self._on_member_select)
        return frame

    def _work_view(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self.stack, fg_color="transparent")
        frame.grid_rowconfigure(2, weight=1)
        frame.grid_columnconfigure(0, weight=1)
        form = ctk.CTkFrame(frame, fg_color="transparent")
        form.grid(row=0, column=0, sticky="ew")
        self.task_title = ctk.CTkEntry(form, placeholder_text="Task", width=280)
        self.task_title.pack(side="left", padx=(0, 6))
        self.task_assignee = ctk.CTkOptionMenu(form, values=["Unassigned"], width=160)
        self.task_assignee.set("Unassigned")
        self.task_assignee.pack(side="left", padx=4)
        self.task_priority = ctk.CTkOptionMenu(form, values=list(PRIORITIES), width=110)
        self.task_priority.set("medium")
        self.task_priority.pack(side="left", padx=4)
        self.task_due = ctk.CTkEntry(form, placeholder_text="Due YYYY-MM-DD", width=140)
        self.task_due.pack(side="left", padx=4)
        self.task_details = ctk.CTkEntry(frame, placeholder_text="Details")
        self.task_details.grid(row=1, column=0, sticky="ew", pady=8)
        actions = ctk.CTkFrame(frame, fg_color="transparent")
        actions.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        # row 2 is both actions and list; put actions in row 2 and list in row 3
        actions.grid_forget()
        frame.grid_rowconfigure(2, weight=0)
        frame.grid_rowconfigure(3, weight=1)
        actions.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkButton(actions, text="Assign work", width=120, command=self._add_task).pack(side="left", padx=(0, 6))
        ctk.CTkButton(actions, text="Suggest tasks", width=130, command=self._suggest_tasks).pack(side="left")
        self.task_list = ctk.CTkScrollableFrame(frame, fg_color="transparent")
        self.task_list.grid(row=3, column=0, sticky="nsew")
        return frame

    def _attendance_view(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self.stack, fg_color="transparent")
        frame.grid_rowconfigure(2, weight=1)
        frame.grid_columnconfigure(0, weight=1)
        bar = ctk.CTkFrame(frame, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(bar, text="Day", text_color=MUTED).pack(side="left", padx=(0, 6))
        self.attendance_day = ctk.CTkEntry(bar, width=140)
        self.attendance_day.insert(0, date.today().isoformat())
        self.attendance_day.pack(side="left", padx=(0, 6))
        ctk.CTkButton(bar, text="Load day", width=100, command=self._load_attendance).pack(side="left", padx=4)
        ctk.CTkButton(bar, text="Save attendance", width=140, command=self._save_attendance).pack(side="left", padx=4)
        self.attendance_rows = ctk.CTkScrollableFrame(frame, fg_color="transparent", height=220)
        self.attendance_rows.grid(row=1, column=0, sticky="ew")
        self.attendance_log = ctk.CTkTextbox(frame)
        self.attendance_log.grid(row=2, column=0, sticky="nsew", pady=(8, 0))
        self.attendance_log.configure(state="disabled")
        return frame

    def _show(self, name: str) -> None:
        self.views[name].tkraise()
        for key, button in self.nav_buttons.items():
            button.configure(fg_color="#2f6fed" if key == name else "transparent")
        if name == "documents":
            self._load_document()
        elif name == "diagrams":
            self._refresh_diagrams()
        elif name == "team":
            self._refresh_members()
        elif name == "work":
            self._refresh_tasks()
        elif name == "attendance":
            self._load_attendance()
        elif name == "overview":
            self._load_overview()

    def _set_status(self, text: str) -> None:
        self.status.configure(text=text)

    def _require_project(self) -> int | None:
        if self.project_id is None:
            self._set_status("Create or select a project first.")
            return None
        return self.project_id

    def _refresh_projects(self, select_id: int | None = None) -> None:
        projects = self.store.projects()
        self._suspend = True
        self.project_list.delete(0, "end")
        self._project_ids = []
        chosen = select_id if select_id is not None else self.project_id
        pick = None
        for index, project in enumerate(projects):
            self.project_list.insert("end", project["name"])
            self._project_ids.append(project["id"])
            if project["id"] == chosen:
                pick = index
        self._suspend = False
        if pick is not None:
            self.project_list.selection_set(pick)
            self.project_list.activate(pick)
            self._open_project(self._project_ids[pick])
        elif projects:
            self.project_list.selection_set(0)
            self._open_project(projects[0]["id"])
        else:
            self.project_id = None
            self.heading.configure(text="No project open")
            self._clear_editors()

    def _on_project_select(self, _event=None) -> None:
        if self._suspend:
            return
        selection = self.project_list.curselection()
        if not selection:
            return
        project_id = self._project_ids[selection[0]]
        if project_id != self.project_id:
            self._save_open_editors()
            self._open_project(project_id)

    def _open_project(self, project_id: int) -> None:
        project = self.store.get_project(project_id)
        if not project:
            return
        self.project_id = project_id
        self.diagram_id = None
        self.heading.configure(text=project["name"])
        self._load_overview()
        self._load_document()
        self._refresh_diagrams()
        self._refresh_members()
        self._refresh_tasks()
        self._load_attendance()
        self._set_status(f"Opened {project['name']}.")

    def _clear_editors(self) -> None:
        self.summary.delete("1.0", "end")
        self.idea.delete("1.0", "end")
        self.counts_label.configure(text="")
        self.doc_body.delete("1.0", "end")
        self.board.set_graph(empty_graph())
        self.mermaid_box.delete("1.0", "end")
        self.member_list.delete(0, "end")
        for child in self.task_list.winfo_children():
            child.destroy()
        self.attendance_log.configure(state="normal")
        self.attendance_log.delete("1.0", "end")
        self.attendance_log.configure(state="disabled")

    def _new_project(self) -> None:
        name = simpledialog.askstring("New project", "Project name", parent=self)
        if not name or not name.strip():
            return
        summary = simpledialog.askstring("New project", "One-line summary, optional", parent=self) or ""
        project_id = self.store.create_project(name.strip(), summary.strip())
        self._refresh_projects(select_id=project_id)
        self._set_status("Project created. Write the idea on Overview, then generate a first plan.")

    def _rename_project(self) -> None:
        project_id = self._require_project()
        if project_id is None:
            return
        current = self.store.get_project(project_id)
        name = simpledialog.askstring("Rename project", "Project name", initialvalue=current["name"], parent=self)
        if not name or not name.strip():
            return
        self.store.update_project(project_id, name=name.strip())
        self._refresh_projects(select_id=project_id)

    def _delete_project(self) -> None:
        project_id = self._require_project()
        if project_id is None:
            return
        project = self.store.get_project(project_id)
        if not messagebox.askyesno("Delete project", f"Delete {project['name']} and its plans, diagrams, team, and attendance?", parent=self):
            return
        self.store.delete_project(project_id)
        self.project_id = None
        self._refresh_projects()
        self._set_status("Project deleted.")

    def _load_overview(self) -> None:
        if self.project_id is None:
            return
        project = self.store.get_project(self.project_id)
        counts = self.store.counts(self.project_id)
        self.summary.delete("1.0", "end")
        self.summary.insert("1.0", project["summary"] or "")
        self.counts_label.configure(
            text=(
                f"Documents with notes: {counts['docs']}    Diagrams: {counts['diagrams']}\n"
                f"Teammates: {counts['members']}    Open work: {counts['open_tasks']} of {counts['tasks']}"
            )
        )

    def _save_summary(self) -> None:
        project_id = self._require_project()
        if project_id is None:
            return
        self.store.update_project(project_id, summary=self.summary.get("1.0", "end").strip())
        self._set_status("Summary saved.")

    def _generate_plan(self) -> None:
        project_id = self._require_project()
        if project_id is None:
            return
        idea = self.idea.get("1.0", "end").strip()
        if not idea:
            self._set_status("Write the project idea first.")
            return
        context = self.store.context_text(project_id)
        self._run_ai("Drafting the first plan…", lambda: self.gemini.plan_project(context, idea), self._apply_plan)

    def _apply_plan(self, data: dict) -> None:
        project_id = self.project_id
        if project_id is None:
            return
        summary = str(data.get("summary") or "").strip()
        if summary:
            self.store.update_project(project_id, summary=summary)
        for kind, title in DOC_KINDS:
            body = data.get(kind)
            if isinstance(body, str) and body.strip():
                self.store.save_document(project_id, kind, title, body.strip())
        diagram = data.get("diagram") if isinstance(data.get("diagram"), dict) else None
        if diagram and (diagram.get("nodes") or diagram.get("mermaid")):
            graph, mermaid = graph_from_ai(diagram, str(diagram.get("kind") or "flowchart"))
            self.store.create_diagram(
                project_id,
                str(diagram.get("name") or "System context"),
                graph["kind"],
                mermaid,
                dumps_graph(graph),
            )
        for task in data.get("tasks") or []:
            if not isinstance(task, dict):
                continue
            title = str(task.get("title") or "").strip()
            if not title:
                continue
            priority = str(task.get("priority") or "medium").lower()
            if priority not in PRIORITIES:
                priority = "medium"
            self.store.add_task(project_id, title, str(task.get("details") or ""), priority=priority)
        for role in data.get("roles") or []:
            if not isinstance(role, dict):
                continue
            name = str(role.get("name") or "").strip()
            if name:
                self.store.add_member(project_id, name, str(role.get("role") or ""), notes=str(role.get("notes") or ""))
        self._open_project(project_id)
        self._set_status("First plan saved. Review Documents, Diagrams, Team, and Work.")

    def _kind_from_label(self, label: str) -> str:
        for kind, title in DOC_KINDS:
            if title == label:
                return kind
        return self.doc_kind

    def _on_doc_kind(self, label: str) -> None:
        self._save_document(quiet=True)
        self.doc_kind = self._kind_from_label(label)
        self._load_document()

    def _load_document(self) -> None:
        if self.project_id is None:
            return
        document = self.store.get_document(self.project_id, self.doc_kind)
        self.doc_body.delete("1.0", "end")
        if document:
            self.doc_body.insert("1.0", document["body"] or "")

    def _save_document(self, quiet: bool = False) -> None:
        if self.project_id is None:
            return
        title = DOC_LABELS.get(self.doc_kind, self.doc_kind)
        self.store.save_document(self.project_id, self.doc_kind, title, self.doc_body.get("1.0", "end").strip())
        if not quiet:
            self._set_status(f"{title} saved.")
            self._load_overview()

    def _draft_document(self) -> None:
        project_id = self._require_project()
        if project_id is None:
            return
        kind = self.doc_kind
        current = self.doc_body.get("1.0", "end").strip()
        instruction = self.doc_instruction.get().strip()
        context = self.store.context_text(project_id)

        def work():
            return self.gemini.draft_document(kind, context, instruction, current)

        def done(text: str) -> None:
            self.doc_body.delete("1.0", "end")
            self.doc_body.insert("1.0", text)
            self._save_document(quiet=True)
            self._set_status(f"{DOC_LABELS.get(kind, kind)} drafted. Edit it, then save again if you change it.")

        self._run_ai("Drafting the document…", work, done)

    def _refine_document(self) -> None:
        if self._require_project() is None:
            return
        kind = self.doc_kind
        current = self.doc_body.get("1.0", "end").strip()
        instruction = self.doc_instruction.get().strip()

        def done(text: str) -> None:
            self.doc_body.delete("1.0", "end")
            self.doc_body.insert("1.0", text)
            self._save_document(quiet=True)
            self._set_status("Revision applied.")

        self._run_ai("Revising the document…", lambda: self.gemini.refine_document(kind, current, instruction), done)

    def _refresh_diagrams(self, select_id: int | None = None) -> None:
        if self.project_id is None:
            return
        diagrams = self.store.diagrams(self.project_id)
        self._suspend = True
        self.diagram_list.delete(0, "end")
        self._diagram_ids = [item["id"] for item in diagrams]
        for item in diagrams:
            self.diagram_list.insert("end", f"{item['name']}  ({item['kind']})")
        target = select_id if select_id is not None else self.diagram_id
        pick = None
        if target in self._diagram_ids:
            pick = self._diagram_ids.index(target)
        elif self._diagram_ids:
            pick = 0
        self._suspend = False
        if pick is None:
            self.diagram_id = None
            self.diagram_name.delete(0, "end")
            self.board.set_graph(empty_graph(self.diagram_kind.get()))
            self.mermaid_box.delete("1.0", "end")
            return
        self.diagram_list.selection_clear(0, "end")
        self.diagram_list.selection_set(pick)
        self._load_diagram(self._diagram_ids[pick])

    def _on_diagram_select(self, _event=None) -> None:
        if self._suspend:
            return
        selection = self.diagram_list.curselection()
        if not selection:
            return
        diagram_id = self._diagram_ids[selection[0]]
        if diagram_id != self.diagram_id:
            self._save_diagram(quiet=True)
            self._load_diagram(diagram_id)

    def _load_diagram(self, diagram_id: int) -> None:
        row = self.store.get_diagram(diagram_id)
        if not row:
            return
        self.diagram_id = diagram_id
        self.diagram_name.delete(0, "end")
        self.diagram_name.insert(0, row["name"])
        kind = row["kind"] if row["kind"] in {"flowchart", "c4", "erd", "sequence"} else "flowchart"
        self.diagram_kind.set(kind)
        graph = loads_graph(row["graph_json"], kind)
        if not graph["nodes"] and (row["mermaid"] or "").strip():
            graph = parse_mermaid(row["mermaid"], kind)
        self.board.set_graph(graph)
        self.mermaid_box.delete("1.0", "end")
        self.mermaid_box.insert("1.0", row["mermaid"] or graph_to_mermaid(graph))

    def _new_diagram(self) -> None:
        project_id = self._require_project()
        if project_id is None:
            return
        kind = self.diagram_kind.get()
        graph = empty_graph(kind)
        diagram_id = self.store.create_diagram(project_id, "Untitled diagram", kind, graph_to_mermaid(graph), dumps_graph(graph))
        self._refresh_diagrams(select_id=diagram_id)
        self._set_status("Empty diagram created. Add boxes, or generate one.")

    def _save_diagram(self, quiet: bool = False) -> None:
        if self.diagram_id is None or self.project_id is None:
            return
        graph = self.board.get_graph()
        graph["kind"] = self.diagram_kind.get()
        mermaid = graph_to_mermaid(graph)
        self.store.save_diagram(
            self.diagram_id,
            self.diagram_name.get().strip() or "Untitled diagram",
            graph["kind"],
            mermaid,
            dumps_graph(graph),
        )
        self.mermaid_box.delete("1.0", "end")
        self.mermaid_box.insert("1.0", mermaid)
        if not quiet:
            self._refresh_diagrams(select_id=self.diagram_id)
            self._set_status("Diagram saved.")

    def _diagram_changed(self) -> None:
        if self.diagram_id is None:
            project_id = self.project_id
            if project_id is None:
                return
            graph = self.board.get_graph()
            graph["kind"] = self.diagram_kind.get()
            self.diagram_id = self.store.create_diagram(
                project_id,
                self.diagram_name.get().strip() or "Untitled diagram",
                graph["kind"],
                graph_to_mermaid(graph),
                dumps_graph(graph),
            )
            self._refresh_diagrams(select_id=self.diagram_id)
            return
        self._save_diagram(quiet=True)

    def _delete_diagram(self) -> None:
        if self.diagram_id is None:
            return
        if not messagebox.askyesno("Delete diagram", "Delete this diagram?", parent=self):
            return
        self.store.delete_diagram(self.diagram_id)
        self.diagram_id = None
        self._refresh_diagrams()
        self._set_status("Diagram deleted.")

    def _on_diagram_kind(self, kind: str) -> None:
        graph = self.board.get_graph()
        graph["kind"] = kind
        self.board.set_graph(graph)
        if self.diagram_id is not None:
            self._save_diagram(quiet=True)

    def _generate_diagram(self) -> None:
        project_id = self._require_project()
        if project_id is None:
            return
        kind = self.diagram_kind.get()
        instruction = self.diagram_instruction.get().strip()
        current = self.mermaid_box.get("1.0", "end").strip()
        context = self.store.context_text(project_id)

        def done(payload: dict) -> None:
            graph, mermaid = graph_from_ai(payload, kind)
            name = str(payload.get("name") or self.diagram_name.get().strip() or "Diagram")
            if self.diagram_id is None:
                self.diagram_id = self.store.create_diagram(project_id, name, graph["kind"], mermaid, dumps_graph(graph))
            else:
                self.store.save_diagram(self.diagram_id, name, graph["kind"], mermaid, dumps_graph(graph))
            self._refresh_diagrams(select_id=self.diagram_id)
            self._set_status("Diagram generated. Drag the boxes to adjust the layout.")

        self._run_ai("Drawing the diagram…", lambda: self.gemini.draft_diagram(kind, context, instruction, current), done)

    def _toggle_mermaid(self) -> None:
        self._mermaid_visible = not self._mermaid_visible
        if self._mermaid_visible:
            if not self.mermaid_box.get("1.0", "end").strip() and self.diagram_id is not None:
                self.mermaid_box.insert("1.0", graph_to_mermaid(self.board.get_graph()))
            self.mermaid_box.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        else:
            self.mermaid_box.grid_remove()

    def _apply_mermaid(self) -> None:
        if self._require_project() is None:
            return
        source = self.mermaid_box.get("1.0", "end").strip()
        if not source:
            self._set_status("Paste mermaid first.")
            return
        graph = parse_mermaid(source, self.diagram_kind.get())
        self.board.set_graph(graph)
        if self.diagram_id is None:
            self._diagram_changed()
        else:
            self._save_diagram(quiet=True)
        self._set_status("Mermaid applied to the canvas.")

    def _export_mermaid(self) -> None:
        if self.diagram_id is None:
            self._set_status("Save or create a diagram first.")
            return
        mermaid = graph_to_mermaid(self.board.get_graph())
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Export mermaid",
            defaultextension=".mmd",
            filetypes=[("Mermaid", "*.mmd"), ("Text", "*.txt")],
            initialfile=f"{self.diagram_name.get().strip() or 'diagram'}.mmd",
        )
        if not path:
            return
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(mermaid + "\n")
        self._set_status(f"Exported mermaid to {path}")

    def _refresh_members(self) -> None:
        if self.project_id is None:
            return
        members = self.store.members(self.project_id)
        self.member_list.delete(0, "end")
        self._member_ids = []
        labels = ["Unassigned"]
        for member in members:
            role = f" — {member['role']}" if member["role"] else ""
            email = f"  <{member['email']}>" if member["email"] else ""
            self.member_list.insert("end", f"{member['name']}{role}{email}")
            self._member_ids.append(member["id"])
            labels.append(member["name"])
        current = self.task_assignee.get()
        self.task_assignee.configure(values=labels)
        self.task_assignee.set(current if current in labels else "Unassigned")

    def _selected_member_id(self) -> int | None:
        selection = self.member_list.curselection()
        if not selection:
            self._set_status("Select a teammate.")
            return None
        return self._member_ids[selection[0]]

    def _on_member_select(self, _event=None) -> None:
        member_id = self._selected_member_id() if self.member_list.curselection() else None
        if member_id is None or self.project_id is None:
            return
        member = next((item for item in self.store.members(self.project_id) if item["id"] == member_id), None)
        if not member:
            return
        for entry, value in (
            (self.member_name, member["name"]),
            (self.member_role, member["role"]),
            (self.member_email, member["email"]),
            (self.member_notes, member["notes"]),
        ):
            entry.delete(0, "end")
            entry.insert(0, value or "")

    def _add_member(self) -> None:
        project_id = self._require_project()
        if project_id is None:
            return
        name = self.member_name.get().strip()
        if not name:
            self._set_status("A teammate needs a name.")
            return
        self.store.add_member(project_id, name, self.member_role.get(), self.member_email.get(), self.member_notes.get())
        self._clear_member_form()
        self._refresh_members()
        self._load_overview()
        self._set_status(f"Added {name}.")

    def _update_member(self) -> None:
        member_id = self._selected_member_id()
        if member_id is None:
            return
        name = self.member_name.get().strip()
        if not name:
            self._set_status("A teammate needs a name.")
            return
        self.store.update_member(member_id, name, self.member_role.get(), self.member_email.get(), self.member_notes.get())
        self._refresh_members()
        self._set_status(f"Updated {name}.")

    def _remove_member(self) -> None:
        member_id = self._selected_member_id()
        if member_id is None:
            return
        if not messagebox.askyesno("Remove teammate", "Remove this teammate and their attendance marks?", parent=self):
            return
        self.store.delete_member(member_id)
        self._clear_member_form()
        self._refresh_members()
        self._load_overview()
        self._set_status("Teammate removed.")

    def _clear_member_form(self) -> None:
        for entry in (self.member_name, self.member_role, self.member_email, self.member_notes):
            entry.delete(0, "end")

    def _suggest_roles(self) -> None:
        project_id = self._require_project()
        if project_id is None:
            return
        context = self.store.context_text(project_id)

        def done(people: list) -> None:
            added = 0
            for person in people:
                if not isinstance(person, dict):
                    continue
                name = str(person.get("name") or "").strip()
                if not name:
                    continue
                self.store.add_member(project_id, name, str(person.get("role") or ""), notes=str(person.get("notes") or ""))
                added += 1
            self._refresh_members()
            self._load_overview()
            self._set_status(f"Added {added} suggested roles. Rename them to real people when the team is known.")

        self._run_ai("Suggesting roles…", lambda: self.gemini.suggest_roles(context, ""), done)

    def _assignee_id(self) -> int | None:
        name = self.task_assignee.get()
        if name == "Unassigned" or self.project_id is None:
            return None
        for member in self.store.members(self.project_id):
            if member["name"] == name:
                return member["id"]
        return None

    def _add_task(self) -> None:
        project_id = self._require_project()
        if project_id is None:
            return
        title = self.task_title.get().strip()
        if not title:
            self._set_status("Write the task first.")
            return
        self.store.add_task(
            project_id,
            title,
            self.task_details.get().strip(),
            assignee_id=self._assignee_id(),
            priority=self.task_priority.get(),
            due_date=self.task_due.get().strip(),
        )
        self.task_title.delete(0, "end")
        self.task_details.delete(0, "end")
        self.task_due.delete(0, "end")
        self._refresh_tasks()
        self._load_overview()
        self._set_status("Work assigned.")

    def _refresh_tasks(self) -> None:
        for child in self.task_list.winfo_children():
            child.destroy()
        if self.project_id is None:
            return
        tasks = self.store.tasks(self.project_id)
        if not tasks:
            ctk.CTkLabel(self.task_list, text="No work assigned yet.", text_color=MUTED).pack(anchor="w", padx=4, pady=4)
            return
        for task in tasks:
            row = ctk.CTkFrame(self.task_list, fg_color=CARD, corner_radius=8)
            row.pack(fill="x", pady=4)
            who = task.get("assignee_name") or "Unassigned"
            due = f"  due {task['due_date']}" if task["due_date"] else ""
            ctk.CTkLabel(
                row,
                text=f"{task['title']}\n{task['priority']} · {who}{due}",
                justify="left",
                anchor="w",
                text_color=TEXT,
            ).pack(side="left", fill="x", expand=True, padx=10, pady=8)
            status = task["status"] if task["status"] in STATUSES else "todo"
            ctk.CTkButton(
                row,
                text=status,
                width=80,
                fg_color=CARD,
                command=lambda task_id=task["id"], status=status: self._cycle_task(task_id, status),
            ).pack(side="left", padx=4)
            ctk.CTkButton(
                row,
                text="Remove",
                width=80,
                fg_color=DANGER,
                hover_color=DANGER_HOVER,
                command=lambda task_id=task["id"]: self._delete_task(task_id),
            ).pack(side="left", padx=(0, 8), pady=8)

    def _cycle_task(self, task_id: int, status: str) -> None:
        nxt = STATUSES[(STATUSES.index(status) + 1) % len(STATUSES)] if status in STATUSES else "todo"
        self.store.update_task_status(task_id, nxt)
        self._refresh_tasks()
        self._load_overview()

    def _delete_task(self, task_id: int) -> None:
        self.store.delete_task(task_id)
        self._refresh_tasks()
        self._load_overview()

    def _suggest_tasks(self) -> None:
        project_id = self._require_project()
        if project_id is None:
            return
        context = self.store.context_text(project_id)

        def done(tasks: list) -> None:
            added = 0
            for task in tasks:
                if not isinstance(task, dict):
                    continue
                title = str(task.get("title") or "").strip()
                if not title:
                    continue
                priority = str(task.get("priority") or "medium").lower()
                if priority not in PRIORITIES:
                    priority = "medium"
                self.store.add_task(project_id, title, str(task.get("details") or ""), priority=priority)
                added += 1
            self._refresh_tasks()
            self._load_overview()
            self._set_status(f"Added {added} suggested tasks. Assign each one to a teammate.")

        self._run_ai("Breaking the work into tasks…", lambda: self.gemini.suggest_tasks(context, ""), done)

    def _load_attendance(self) -> None:
        for child in self.attendance_rows.winfo_children():
            child.destroy()
        self._attendance_choice = {}
        if self.project_id is None:
            return
        day = self.attendance_day.get().strip() or date.today().isoformat()
        marks = self.store.attendance_for_day(self.project_id, day)
        members = self.store.members(self.project_id)
        if not members:
            ctk.CTkLabel(self.attendance_rows, text="Add teammates before marking attendance.", text_color=MUTED).pack(anchor="w")
        for member in members:
            row = ctk.CTkFrame(self.attendance_rows, fg_color="transparent")
            row.pack(fill="x", pady=3)
            ctk.CTkLabel(row, text=member["name"], width=180, anchor="w").pack(side="left")
            variable = tk.StringVar(value=marks.get(member["id"], "present"))
            self._attendance_choice[member["id"]] = variable
            for status in ATTENDANCE:
                ctk.CTkRadioButton(row, text=status, variable=variable, value=status).pack(side="left", padx=8)
        lines = []
        for mark in self.store.recent_attendance(self.project_id):
            note = f" — {mark['note']}" if mark["note"] else ""
            lines.append(f"{mark['day']}  {mark['name']}  {mark['status']}{note}")
        self.attendance_log.configure(state="normal")
        self.attendance_log.delete("1.0", "end")
        self.attendance_log.insert("1.0", "\n".join(lines) or "No attendance saved yet.")
        self.attendance_log.configure(state="disabled")

    def _save_attendance(self) -> None:
        project_id = self._require_project()
        if project_id is None:
            return
        day = self.attendance_day.get().strip()
        if not day:
            self._set_status("Enter the day as YYYY-MM-DD.")
            return
        if not self._attendance_choice:
            self._set_status("Add teammates before marking attendance.")
            return
        for member_id, variable in self._attendance_choice.items():
            self.store.set_attendance(project_id, member_id, day, variable.get())
        self._load_attendance()
        self._set_status(f"Attendance saved for {day}.")

    def _open_settings(self) -> None:
        window = ctk.CTkToplevel(self)
        window.title("Settings")
        window.geometry("460x280")
        window.transient(self)
        window.grab_set()
        source = key_source() or "missing"
        ctk.CTkLabel(window, text=f"Gemini key: {source}", text_color=TEXT).pack(anchor="w", padx=16, pady=(16, 6))
        ctk.CTkLabel(
            window,
            text="Paste a new key to replace the one stored in this project's .env file. The key is not shown again.",
            wraplength=420,
            justify="left",
            text_color=MUTED,
        ).pack(anchor="w", padx=16)
        key_entry = ctk.CTkEntry(window, placeholder_text="New Gemini API key", show="*")
        key_entry.pack(fill="x", padx=16, pady=8)
        ctk.CTkLabel(window, text="Model", text_color=MUTED).pack(anchor="w", padx=16)
        model_entry = ctk.CTkEntry(window)
        model_entry.insert(0, load_model())
        model_entry.pack(fill="x", padx=16, pady=8)

        def save() -> None:
            model = model_entry.get().strip() or load_model()
            pasted = key_entry.get().strip()
            if pasted:
                save_api_key(pasted, model)
            else:
                save_model(model)
            self.gemini = Gemini()
            self._set_status(f"Settings saved. Model is {load_model()}. Key source: {key_source() or 'missing'}.")
            window.destroy()

        ctk.CTkButton(window, text="Save settings", command=save).pack(anchor="w", padx=16, pady=8)

    def _save_open_editors(self) -> None:
        if self.project_id is None:
            return
        self.store.update_project(self.project_id, summary=self.summary.get("1.0", "end").strip())
        self._save_document(quiet=True)
        self._save_diagram(quiet=True)

    def _run_ai(self, label: str, work, done) -> None:
        if self._busy:
            self._set_status("Gemini is still working on the last request.")
            return
        self._busy = True
        self._set_status(label)

        def runner() -> None:
            try:
                result = work()
            except Exception as exc:
                self.after(0, lambda exc=exc: self._ai_failed(exc))
                return
            self.after(0, lambda result=result: self._ai_finished(result, done))

        threading.Thread(target=runner, daemon=True).start()

    def _ai_finished(self, result, done) -> None:
        self._busy = False
        try:
            done(result)
        except Exception as exc:
            messagebox.showerror("Arch AI", str(exc), parent=self)
            self._set_status("The result could not be saved.")

    def _ai_failed(self, exc: Exception) -> None:
        self._busy = False
        if isinstance(exc, OutOfTokens):
            self._set_status(str(exc))
            messagebox.showwarning("Gemini", str(exc), parent=self)
            return
        messagebox.showerror("Gemini", str(exc), parent=self)
        self._set_status(str(exc))

    def _close(self) -> None:
        try:
            self._save_open_editors()
            self.store.conn.close()
        finally:
            self.destroy()


def main() -> None:
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    app = ArchApp()
    app.mainloop()
