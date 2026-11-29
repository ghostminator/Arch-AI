"""Local SQLite store for one planning workspace per project."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from arch_ai.config import DOC_KINDS


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._schema()

    def _schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY,
                project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                kind TEXT NOT NULL,
                title TEXT NOT NULL,
                body TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, kind)
            );
            CREATE TABLE IF NOT EXISTS diagrams (
                id INTEGER PRIMARY KEY,
                project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                kind TEXT NOT NULL,
                mermaid TEXT NOT NULL DEFAULT '',
                graph_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS members (
                id INTEGER PRIMARY KEY,
                project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY,
                project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                details TEXT NOT NULL DEFAULT '',
                assignee_id INTEGER,
                status TEXT NOT NULL DEFAULT 'todo',
                priority TEXT NOT NULL DEFAULT 'medium',
                due_date TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS attendance (
                id INTEGER PRIMARY KEY,
                project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
                day TEXT NOT NULL,
                status TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                UNIQUE(project_id, member_id, day)
            );
            """
        )
        self.conn.commit()

    def projects(self) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM projects ORDER BY updated_at DESC, id DESC").fetchall()
        return [dict(row) for row in rows]

    def get_project(self, project_id: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return dict(row) if row else None

    def create_project(self, name: str, summary: str = "") -> int:
        now = _now()
        cur = self.conn.execute(
            "INSERT INTO projects (name, summary, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (name.strip(), summary.strip(), now, now),
        )
        project_id = int(cur.lastrowid)
        for kind, title in DOC_KINDS:
            self.conn.execute(
                """
                INSERT INTO documents (project_id, kind, title, body, updated_at)
                VALUES (?, ?, ?, '', ?)
                """,
                (project_id, kind, title, now),
            )
        self.conn.commit()
        return project_id

    def update_project(self, project_id: int, name: str | None = None, summary: str | None = None) -> None:
        current = self.get_project(project_id)
        if not current:
            return
        self.conn.execute(
            "UPDATE projects SET name = ?, summary = ?, updated_at = ? WHERE id = ?",
            (
                current["name"] if name is None else name.strip(),
                current["summary"] if summary is None else summary.strip(),
                _now(),
                project_id,
            ),
        )
        self.conn.commit()

    def delete_project(self, project_id: int) -> None:
        self.conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        self.conn.commit()

    def documents(self, project_id: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM documents WHERE project_id = ? ORDER BY id",
            (project_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_document(self, project_id: int, kind: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM documents WHERE project_id = ? AND kind = ?",
            (project_id, kind),
        ).fetchone()
        return dict(row) if row else None

    def save_document(self, project_id: int, kind: str, title: str, body: str) -> None:
        now = _now()
        self.conn.execute(
            """
            INSERT INTO documents (project_id, kind, title, body, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(project_id, kind) DO UPDATE SET
                title = excluded.title,
                body = excluded.body,
                updated_at = excluded.updated_at
            """,
            (project_id, kind, title, body, now),
        )
        self.touch(project_id)
        self.conn.commit()

    def diagrams(self, project_id: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM diagrams WHERE project_id = ? ORDER BY updated_at DESC, id DESC",
            (project_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_diagram(self, diagram_id: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM diagrams WHERE id = ?", (diagram_id,)).fetchone()
        return dict(row) if row else None

    def create_diagram(self, project_id: int, name: str, kind: str, mermaid: str = "", graph_json: str = "{}") -> int:
        now = _now()
        cur = self.conn.execute(
            """
            INSERT INTO diagrams (project_id, name, kind, mermaid, graph_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (project_id, name.strip() or "Untitled diagram", kind, mermaid, graph_json, now),
        )
        self.touch(project_id)
        self.conn.commit()
        return int(cur.lastrowid)

    def save_diagram(self, diagram_id: int, name: str, kind: str, mermaid: str, graph_json: str) -> None:
        row = self.get_diagram(diagram_id)
        if not row:
            return
        self.conn.execute(
            """
            UPDATE diagrams
            SET name = ?, kind = ?, mermaid = ?, graph_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (name.strip() or "Untitled diagram", kind, mermaid, graph_json, _now(), diagram_id),
        )
        self.touch(row["project_id"])
        self.conn.commit()

    def delete_diagram(self, diagram_id: int) -> None:
        row = self.get_diagram(diagram_id)
        if not row:
            return
        self.conn.execute("DELETE FROM diagrams WHERE id = ?", (diagram_id,))
        self.touch(row["project_id"])
        self.conn.commit()

    def members(self, project_id: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM members WHERE project_id = ? ORDER BY name COLLATE NOCASE",
            (project_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def add_member(self, project_id: int, name: str, role: str = "", email: str = "", notes: str = "") -> int:
        cur = self.conn.execute(
            "INSERT INTO members (project_id, name, role, email, notes) VALUES (?, ?, ?, ?, ?)",
            (project_id, name.strip(), role.strip(), email.strip(), notes.strip()),
        )
        self.touch(project_id)
        self.conn.commit()
        return int(cur.lastrowid)

    def update_member(self, member_id: int, name: str, role: str = "", email: str = "", notes: str = "") -> None:
        row = self.conn.execute("SELECT project_id FROM members WHERE id = ?", (member_id,)).fetchone()
        if not row:
            return
        self.conn.execute(
            "UPDATE members SET name = ?, role = ?, email = ?, notes = ? WHERE id = ?",
            (name.strip(), role.strip(), email.strip(), notes.strip(), member_id),
        )
        self.touch(row["project_id"])
        self.conn.commit()

    def delete_member(self, member_id: int) -> None:
        row = self.conn.execute("SELECT project_id FROM members WHERE id = ?", (member_id,)).fetchone()
        if not row:
            return
        self.conn.execute("DELETE FROM members WHERE id = ?", (member_id,))
        self.touch(row["project_id"])
        self.conn.commit()

    def tasks(self, project_id: int) -> list[dict]:
        rows = self.conn.execute(
            """
            SELECT tasks.*, members.name AS assignee_name
            FROM tasks
            LEFT JOIN members ON members.id = tasks.assignee_id
            WHERE tasks.project_id = ?
            ORDER BY
                CASE tasks.status WHEN 'todo' THEN 0 WHEN 'doing' THEN 1 ELSE 2 END,
                CASE tasks.priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
                tasks.id DESC
            """,
            (project_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def add_task(
        self,
        project_id: int,
        title: str,
        details: str = "",
        assignee_id: int | None = None,
        status: str = "todo",
        priority: str = "medium",
        due_date: str = "",
    ) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO tasks (project_id, title, details, assignee_id, status, priority, due_date)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (project_id, title.strip(), details.strip(), assignee_id, status, priority, due_date.strip()),
        )
        self.touch(project_id)
        self.conn.commit()
        return int(cur.lastrowid)

    def update_task_status(self, task_id: int, status: str) -> None:
        row = self.conn.execute("SELECT project_id FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not row:
            return
        self.conn.execute("UPDATE tasks SET status = ? WHERE id = ?", (status, task_id))
        self.touch(row["project_id"])
        self.conn.commit()

    def delete_task(self, task_id: int) -> None:
        row = self.conn.execute("SELECT project_id FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not row:
            return
        self.conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        self.touch(row["project_id"])
        self.conn.commit()

    def set_attendance(self, project_id: int, member_id: int, day: str, status: str, note: str = "") -> None:
        self.conn.execute(
            """
            INSERT INTO attendance (project_id, member_id, day, status, note)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(project_id, member_id, day) DO UPDATE SET
                status = excluded.status,
                note = excluded.note
            """,
            (project_id, member_id, day, status, note.strip()),
        )
        self.touch(project_id)
        self.conn.commit()

    def attendance_for_day(self, project_id: int, day: str) -> dict[int, str]:
        rows = self.conn.execute(
            "SELECT member_id, status FROM attendance WHERE project_id = ? AND day = ?",
            (project_id, day),
        ).fetchall()
        return {int(row["member_id"]): row["status"] for row in rows}

    def recent_attendance(self, project_id: int, limit: int = 40) -> list[dict]:
        rows = self.conn.execute(
            """
            SELECT attendance.day, attendance.status, attendance.note, members.name
            FROM attendance
            JOIN members ON members.id = attendance.member_id
            WHERE attendance.project_id = ?
            ORDER BY attendance.day DESC, members.name
            LIMIT ?
            """,
            (project_id, limit),
        ).fetchall()
        return [dict(row) for row in rows]

    def context_text(self, project_id: int) -> str:
        project = self.get_project(project_id)
        if not project:
            return ""
        lines = [f"Project: {project['name']}", project["summary"] or ""]
        for doc in self.documents(project_id):
            body = (doc["body"] or "").strip()
            if body:
                lines.append(f"\n## {doc['title']}\n{body[:2500]}")
        members = self.members(project_id)
        if members:
            lines.append("\nTeam:")
            for member in members:
                lines.append(f"- {member['name']} ({member['role']})")
        tasks = self.tasks(project_id)
        if tasks:
            lines.append("\nTasks:")
            for task in tasks[:40]:
                lines.append(f"- [{task['status']}/{task['priority']}] {task['title']}")
        diagrams = self.diagrams(project_id)
        if diagrams:
            lines.append("\nDiagrams:")
            for diagram in diagrams[:6]:
                lines.append(f"- {diagram['name']} ({diagram['kind']})")
                snippet = (diagram["mermaid"] or "").strip()
                if snippet:
                    lines.append(snippet[:700])
        text = "\n".join(lines).strip()
        return text[:12000]

    def counts(self, project_id: int) -> dict[str, int]:
        def count(sql: str) -> int:
            return int(self.conn.execute(sql, (project_id,)).fetchone()[0])

        return {
            "docs": count("SELECT COUNT(*) FROM documents WHERE project_id = ? AND length(trim(body)) > 0"),
            "diagrams": count("SELECT COUNT(*) FROM diagrams WHERE project_id = ?"),
            "members": count("SELECT COUNT(*) FROM members WHERE project_id = ?"),
            "tasks": count("SELECT COUNT(*) FROM tasks WHERE project_id = ?"),
            "open_tasks": count("SELECT COUNT(*) FROM tasks WHERE project_id = ? AND status != 'done'"),
        }

    def touch(self, project_id: int) -> None:
        self.conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (_now(), project_id))
