"""Gemini calls for planning. Quota and token limits become OutOfTokens."""

from __future__ import annotations

import json
import re

from arch_ai.config import load_api_key, load_model

DOC_GUIDE = {
    "brief": "Write a project brief with the problem, users, goals, scope, non-goals, and success criteria.",
    "requirements": "Write functional requirements, non-functional requirements, and a short user-story list.",
    "architecture": "Describe the architecture: users, containers, data stores, main interactions, and risks.",
    "design": "Write a design note covering modules, responsibilities, the data model, and important interfaces.",
    "api": "Draft the API plan. List resources, endpoints, requests, and responses. Include a compact OpenAPI-style sketch.",
    "decisions": "Write short architecture decision records for the main technical choices.",
    "notes": "Turn the instruction into clear planning notes the team can edit.",
}

SYSTEM = (
    "You are Arch AI, a planner for the first stage of a software project. "
    "Be concrete, structured, and concise. Prefer editable engineering output over slogans. "
    "When asked for JSON, return only JSON with no markdown fence."
)


class OutOfTokens(Exception):
    """Gemini rejected the call because the quota or token budget is used up."""

    def __init__(self, seconds: int | None = None, daily: bool = False, reason: str = "tokens"):
        self.seconds = seconds
        self.daily = daily
        self.reason = reason
        if reason == "busy":
            message = "Gemini is busy right now."
        elif daily:
            message = "Gemini is out of tokens until the quota resets."
        elif seconds:
            message = f"Gemini is out of tokens. Wait {seconds} seconds."
        else:
            message = "Gemini is out of tokens."
        super().__init__(message)


class Gemini:
    def __init__(self, api_key: str | None = None, model: str | None = None):
        self.api_key = api_key if api_key is not None else load_api_key()
        self.model = model or load_model()

    def plan_project(self, context: str, idea: str) -> dict:
        prompt = f"""
Create a first-stage plan for this software project.
Return JSON with this shape:
{{
  "summary": "one short paragraph",
  "brief": "markdown",
  "requirements": "markdown",
  "architecture": "markdown",
  "design": "markdown",
  "api": "markdown API plan",
  "decisions": "markdown decision records",
  "diagram": {{
    "name": "System context",
    "kind": "flowchart",
    "direction": "TD",
    "mermaid": "flowchart TD\\n  user[User] --> app[App]",
    "nodes": [{{"id": "user", "label": "User", "shape": "person"}}],
    "edges": [{{"from": "user", "to": "app", "label": "uses"}}]
  }},
  "tasks": [{{"title": "", "details": "", "priority": "high"}}],
  "roles": [{{"name": "Backend", "role": "API and data", "notes": ""}}]
}}
Use 6 to 12 diagram nodes. Shapes must be one of rect, rounded, diamond, cylinder, person, circle.
Use 6 to 12 tasks with priority high, medium, or low.
Use 3 to 6 roles. Put the role title in name so a person can rename it later.
The mermaid must describe the same nodes and edges.
Fill api with endpoints and decisions with the main technical choices.

Existing notes:
{context or "(none yet)"}

Idea:
{idea}
"""
        return _as_object(self._json(prompt))

    def draft_document(self, kind: str, context: str, instruction: str, current: str) -> str:
        guide = DOC_GUIDE.get(kind, DOC_GUIDE["notes"])
        prompt = f"""
{guide}
Return markdown only. Do not wrap it in a code fence.
Follow the extra instruction when it is not empty.

Project context:
{context or "(none yet)"}

Extra instruction:
{instruction or "(none)"}

Current draft, which you may replace or improve:
{current or "(empty)"}
"""
        return self._text(prompt).strip()

    def refine_document(self, kind: str, current: str, instruction: str) -> str:
        prompt = f"""
Revise this {kind} document.
Return the full updated markdown only, with no code fence.
Instruction: {instruction or "Make it clearer and more specific."}

Document:
{current or "(empty)"}
"""
        return self._text(prompt).strip()

    def draft_summary(self, context: str, instruction: str) -> str:
        prompt = f"""
Write a short project summary in one paragraph of plain text. No title and no markdown.
Instruction: {instruction or "Summarize the product and who it is for."}

Context:
{context or "(none yet)"}
"""
        return self._text(prompt).strip()

    def draft_diagram(self, kind: str, context: str, instruction: str, current_mermaid: str) -> dict:
        prompt = f"""
Design a {kind} diagram for this project.
Return JSON:
{{
  "name": "diagram name",
  "kind": "{kind}",
  "direction": "TD",
  "mermaid": "valid mermaid for this diagram",
  "nodes": [{{"id": "a", "label": "A", "shape": "rect", "columns": []}}],
  "edges": [{{"from": "a", "to": "b", "label": ""}}]
}}
Shapes: rect, rounded, diamond, cylinder, person, circle.
For an erd, put columns as {{"name": "id", "type": "int", "key": "PK"}}.
For a sequence, nodes are participants and edges are messages in order.
Keep 4 to 12 nodes. Match mermaid to the nodes and edges.
Instruction: {instruction or "Show the main parts of the system."}

Context:
{context or "(none)"}

Current mermaid, if revising:
{current_mermaid or "(none)"}
"""
        data = _as_object(self._json(prompt))
        data.setdefault("kind", kind)
        return data

    def suggest_roles(self, context: str, instruction: str) -> list[dict]:
        prompt = f"""
Suggest the roles needed to start building this project.
Return JSON: {{"people": [{{"name": "Backend", "role": "API and database", "notes": ""}}]}}
Use 3 to 6 people. name is a role title the team can rename.

Context:
{context or "(none)"}

Instruction:
{instruction or "Cover design, client, server, and data."}
"""
        data = _as_object(self._json(prompt))
        people = data.get("people") or data.get("roles") or []
        return people if isinstance(people, list) else []

    def suggest_tasks(self, context: str, instruction: str) -> list[dict]:
        prompt = f"""
Break the first stage of this project into tasks.
Return JSON: {{"tasks": [{{"title": "", "details": "", "priority": "medium"}}]}}
Use 6 to 12 tasks a small team could start now. priority is high, medium, or low.

Context:
{context or "(none)"}

Instruction:
{instruction or "Focus on planning, setup, and the first usable slice."}
"""
        data = _as_object(self._json(prompt))
        tasks = data.get("tasks") or []
        return tasks if isinstance(tasks, list) else []

    def _text(self, prompt: str) -> str:
        return self._call(prompt, json_mode=False)

    def _json(self, prompt: str):
        text = self._call(prompt, json_mode=True)
        return loads_json(text)

    def _call(self, prompt: str, json_mode: bool) -> str:
        if not self.api_key:
            raise RuntimeError(
                "No Gemini API key was found. Put it in Downloads\\api.txt or in arch-ai\\.env as GEMINI_API_KEY."
            )
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise RuntimeError("Install dependencies with: pip install customtkinter google-genai") from exc

        client = genai.Client(api_key=self.api_key)
        config_kwargs = {
            "system_instruction": SYSTEM,
            "temperature": 0.3 if json_mode else 0.4,
        }
        if json_mode:
            config_kwargs["response_mime_type"] = "application/json"
        try:
            response = client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=types.GenerateContentConfig(**config_kwargs),
            )
        except Exception as exc:
            quota = classify_error(exc)
            if quota:
                raise quota from exc
            if json_mode and "mime" in str(exc).lower():
                return self._call(prompt, json_mode=False)
            raise RuntimeError(friendly_error(exc)) from exc
        finally:
            close = getattr(client, "close", None)
            if close:
                try:
                    close()
                except Exception:
                    pass
        text = getattr(response, "text", None) or ""
        if not text.strip():
            raise RuntimeError("Gemini returned an empty response. Try again with a shorter prompt.")
        return text


def _as_object(data) -> dict:
    if isinstance(data, dict):
        return data
    raise RuntimeError("Gemini returned JSON in an unexpected shape. Try again.")


def loads_json(text: str):
    raw = text.strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        start, end = raw.find("{"), raw.rfind("}")
        if start >= 0 and end > start:
            return json.loads(raw[start : end + 1])
        start, end = raw.find("["), raw.rfind("]")
        if start >= 0 and end > start:
            return json.loads(raw[start : end + 1])
        raise RuntimeError("Gemini did not return valid JSON. Try again.") from None


def _exception_text(exc: Exception) -> str:
    parts = [str(exc)]
    for attr in ("message", "details", "status"):
        value = getattr(exc, attr, None)
        if value:
            parts.append(str(value))
    response = getattr(exc, "response", None)
    if response is not None:
        try:
            parts.append(str(response.text))
        except Exception:
            parts.append(str(response))
    return "\n".join(parts)


def _status_code(exc: Exception) -> int | None:
    for attr in ("code", "status_code"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    match = re.search(r"\b(429|503)\b", str(exc))
    if match:
        return int(match.group(1))
    return None


def _retry_seconds(text: str) -> int | None:
    delay = re.search(r"retryDelay['\"]?\s*[:=]\s*['\"](\d+(?:\.\d+)?)s", text, re.I)
    if delay:
        return max(1, int(float(delay.group(1))) + 1)
    match = re.search(
        r"retry(?:\s+in|\s+after)?\s+(\d+(?:\.\d+)?)\s*(seconds|second|sec|s|minutes|minute|min|m)\b",
        text,
        re.I,
    )
    if not match:
        return None
    amount = float(match.group(1))
    if match.group(2).lower().startswith("m"):
        amount *= 60
    return max(1, int(amount) + 1)


def classify_error(exc: Exception) -> OutOfTokens | None:
    text = _exception_text(exc)
    low = text.lower()
    code = _status_code(exc)
    invalid_key = any(
        phrase in low
        for phrase in ("api key not valid", "invalid api key", "api_key_invalid", "permission_denied")
    )
    quota_words = (
        "resource_exhausted",
        "resource exhausted",
        "quota",
        "rate limit",
        "rate_limit",
        "too many requests",
        "exceeded your current quota",
        "insufficient tokens",
        "out of tokens",
        "token quota",
        "token limit",
        "tokens per",
        "daily limit",
        "spending cap",
    )
    if invalid_key and code != 429 and not any(word in low for word in quota_words):
        return None
    if code not in {429, 503} and not any(word in low for word in quota_words):
        return None
    daily = any(phrase in low for phrase in ("per day", "daily", "requests per day", "quota metric"))
    seconds = _retry_seconds(text)
    busy = code == 503 and not any(word in low for word in quota_words)
    if busy:
        return OutOfTokens(seconds=seconds or 30, daily=False, reason="busy")
    if daily and (seconds is None or seconds > 3600):
        return OutOfTokens(seconds=None, daily=True, reason="tokens")
    if seconds is None:
        seconds = 60
    return OutOfTokens(seconds=seconds, daily=False, reason="tokens")


def friendly_error(exc: Exception) -> str:
    text = _exception_text(exc)
    low = text.lower()
    if "api key" in low or "api_key" in low:
        return "Gemini rejected the API key. Check Downloads\\api.txt or the GEMINI_API_KEY line in .env."
    if "not found" in low or "not_found" in low or "404" in text:
        return "That Gemini model was not found. Open Settings and try gemini-3.8-flash or gemini-3.6-flash."
    first = text.strip().splitlines()[0] if text.strip() else "Gemini request failed."
    return first[:500]
