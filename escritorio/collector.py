"""Coleta local dos chats MC- e do estado de cada trabalho."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from pathlib import Path

MC_PREFIX = re.compile(r"^\s*MC\s*[-–—]\s*", re.IGNORECASE)
USER_QUERY = re.compile(r"<user_query>\s*(.*?)\s*</user_query>", re.DOTALL | re.IGNORECASE)
WORKING_WINDOW_MS = 25_000
HOOK_WORKING_WINDOW_MS = 45_000

STATUS_WORKING = "working"
STATUS_NEEDS_YOU = "needs_you"
STATUS_DONE = "done"
STATUS_FAILED = "failed"


def home() -> Path:
    return Path.home()


def office_dir() -> Path:
    path = home() / ".cursor" / "mc-office"
    path.mkdir(parents=True, exist_ok=True)
    return path


def events_path() -> Path:
    return office_dir() / "events.jsonl"


def is_mc_label(text: str | None) -> bool:
    return bool(text and MC_PREFIX.match(text))


def display_name(title: str | None, prompt: str | None) -> str:
    for candidate in (title, prompt):
        if is_mc_label(candidate):
            return candidate.strip().splitlines()[0][:80]
    if title:
        return title.strip()[:80]
    if prompt:
        return prompt.strip().splitlines()[0][:80]
    return "MC-trabalho"


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _connect_ro(path: Path) -> sqlite3.Connection | None:
    if not path.exists():
        return None
    try:
        return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=1)
    except Exception:
        return None


def _extract_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                if item.get("type") == "text" and item.get("text"):
                    parts.append(str(item["text"]))
                elif item.get("text"):
                    parts.append(str(item["text"]))
        return "\n".join(parts)
    if isinstance(content, dict) and content.get("text"):
        return str(content["text"])
    return ""


def _user_prompt_from_text(text: str) -> str:
    match = USER_QUERY.search(text or "")
    if match:
        return match.group(1).strip()
    return (text or "").strip()


def _transcript_paths() -> list[Path]:
    roots = [
        home() / ".grok" / "agent-host-daemon" / "projects",
        home() / ".cursor" / "projects",
    ]
    found: list[Path] = []
    for root in roots:
        if not root.exists():
            continue
        found.extend(root.glob("*/agent-transcripts/*/*.jsonl"))
    return found


def _read_transcript_summary(path: Path) -> dict:
    first_prompt = ""
    last_role = ""
    last_had_tools = False
    last_text = ""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                role = row.get("role") or ""
                message = row.get("message") or {}
                content = message.get("content") if isinstance(message, dict) else row.get("content")
                text = _extract_text(content)
                had_tools = False
                if isinstance(content, list):
                    had_tools = any(
                        isinstance(item, dict) and item.get("type") in {"tool_use", "tool_call"}
                        for item in content
                    )
                if role == "user" and not first_prompt:
                    first_prompt = _user_prompt_from_text(text)
                last_role = role
                last_had_tools = had_tools
                last_text = text
    except Exception:
        pass
    mtime_ms = int(path.stat().st_mtime * 1000) if path.exists() else 0
    return {
        "first_prompt": first_prompt,
        "last_role": last_role,
        "last_had_tools": last_had_tools,
        "last_text": last_text[:240],
        "mtime_ms": mtime_ms,
        "path": str(path),
    }


def load_hook_events(limit: int = 400) -> list[dict]:
    path = events_path()
    if not path.exists():
        return []
    rows: list[dict] = []
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except Exception:
        return []
    for line in lines[-limit:]:
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _latest_hook_by_session(events: list[dict]) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for event in events:
        session_id = str(event.get("session_id") or event.get("conversation_id") or "")
        if not session_id:
            continue
        latest[session_id] = event
    return latest


def _hook_prompt_by_session(events: list[dict]) -> dict[str, str]:
    prompts: dict[str, str] = {}
    for event in events:
        session_id = str(event.get("session_id") or event.get("conversation_id") or "")
        prompt = str(event.get("prompt") or "")
        if session_id and prompt:
            prompts[session_id] = prompt
        elif prompt and is_mc_label(prompt):
            prompts.setdefault("_last_mc_prompt", prompt)
    return prompts


def load_session_metas() -> dict[str, dict]:
    sessions = home() / ".grok" / "agent-host-daemon" / "sessions"
    metas: dict[str, dict] = {}
    if not sessions.exists():
        return metas
    for meta_path in sessions.glob("*/meta.json"):
        data = _read_json(meta_path)
        if not data:
            continue
        session_id = str(data.get("sessionId") or meta_path.parent.name)
        metas[session_id] = data
    return metas


def load_composer_headers() -> dict[str, dict]:
    db = Path(os.environ.get("APPDATA", "")) / "Cursor" / "User" / "globalStorage" / "state.vscdb"
    con = _connect_ro(db)
    headers: dict[str, dict] = {}
    if con is None:
        return headers
    try:
        rows = con.execute(
            "SELECT composerId, workspaceId, createdAt, lastUpdatedAt, isArchived, isSubagent, value FROM composerHeaders"
        ).fetchall()
    except Exception:
        con.close()
        return headers
    for composer_id, workspace_id, created, updated, archived, is_sub, value in rows:
        payload = {}
        if value:
            try:
                payload = json.loads(value)
            except json.JSONDecodeError:
                payload = {}
        headers[str(composer_id)] = {
            "composerId": composer_id,
            "workspaceId": workspace_id,
            "createdAt": created or payload.get("createdAt"),
            "lastUpdatedAt": updated or payload.get("lastUpdatedAt"),
            "isArchived": bool(archived or payload.get("isArchived")),
            "isSubagent": bool(is_sub),
            "name": payload.get("name"),
            "subtitle": payload.get("subtitle"),
            "hasUnreadMessages": bool(payload.get("hasUnreadMessages")),
            "hasBlockingPendingActions": bool(payload.get("hasBlockingPendingActions")),
            "hasPendingPlan": bool(payload.get("hasPendingPlan")),
            "isDraft": bool(payload.get("isDraft")),
        }
    con.close()
    return headers


def _status_for(
    *,
    now_ms: int,
    updated_ms: int,
    transcript: dict | None,
    header: dict | None,
    hook: dict | None,
) -> str:
    if header and (header.get("hasBlockingPendingActions") or header.get("hasPendingPlan")):
        return STATUS_NEEDS_YOU

    hook_event = str((hook or {}).get("event") or "")
    hook_status = str((hook or {}).get("status") or "")
    hook_ms = int((hook or {}).get("at_ms") or 0)

    if hook_event == "stop":
        if hook_status == "error":
            return STATUS_FAILED
        if hook_status == "aborted":
            return STATUS_NEEDS_YOU
        if now_ms - hook_ms < 8_000:
            return STATUS_DONE
        return STATUS_DONE

    if hook_event in {"beforeSubmitPrompt", "preToolUse", "sessionStart", "afterAgentThought"}:
        if now_ms - hook_ms <= HOOK_WORKING_WINDOW_MS:
            return STATUS_WORKING

    if transcript:
        last_role = transcript.get("last_role")
        mtime_ms = int(transcript.get("mtime_ms") or 0)
        fresh = now_ms - max(updated_ms, mtime_ms) <= WORKING_WINDOW_MS
        if last_role == "user" and fresh:
            return STATUS_WORKING
        if last_role == "assistant" and transcript.get("last_had_tools") and fresh:
            return STATUS_WORKING
        if fresh and last_role in {"user", "assistant"}:
            if last_role == "assistant" and not transcript.get("last_had_tools"):
                return STATUS_DONE
            return STATUS_WORKING

    if updated_ms and now_ms - updated_ms <= WORKING_WINDOW_MS:
        return STATUS_WORKING
    return STATUS_DONE


def collect_office(now_ms: int | None = None) -> dict:
    now_ms = now_ms or int(time.time() * 1000)
    metas = load_session_metas()
    headers = load_composer_headers()
    events = load_hook_events()
    hooks = _latest_hook_by_session(events)
    hook_prompts = _hook_prompt_by_session(events)

    transcripts: dict[str, dict] = {}
    for path in _transcript_paths():
        session_id = path.parent.name
        if path.stem != session_id:
            continue
        transcripts[session_id] = _read_transcript_summary(path)

    ids = set(metas) | set(headers) | set(transcripts) | set(hooks)
    jobs = []
    ignored = 0

    for session_id in ids:
        if session_id in {"empty-state-draft"} or str(session_id).startswith("draft-"):
            continue
        meta = metas.get(session_id) or {}
        header = headers.get(session_id) or {}
        transcript = transcripts.get(session_id)
        hook = hooks.get(session_id)
        if header.get("isDraft") or header.get("isSubagent") or meta.get("isArchived") or header.get("isArchived"):
            continue

        title = header.get("name") or meta.get("title") or ""
        prompt = (transcript or {}).get("first_prompt") or hook_prompts.get(session_id) or ""
        latest_hook_prompt = str((hook or {}).get("prompt") or "")
        mc = is_mc_label(title) or is_mc_label(prompt) or is_mc_label(latest_hook_prompt)
        if not mc:
            ignored += 1
            continue
        known = session_id in metas or session_id in headers or session_id in transcripts
        hook_ms = int((hook or {}).get("at_ms") or 0)
        if not known and (not hook_ms or now_ms - hook_ms > 10 * 60 * 1000):
            continue

        updated_ms = int(
            meta.get("updatedAtMs")
            or header.get("lastUpdatedAt")
            or (transcript or {}).get("mtime_ms")
            or (hook or {}).get("at_ms")
            or 0
        )
        status = _status_for(
            now_ms=now_ms,
            updated_ms=updated_ms,
            transcript=transcript,
            header=header,
            hook=hook,
        )
        workspace = ""
        paths = meta.get("workspacePaths") or []
        if paths:
            workspace = str(paths[0])
        jobs.append(
            {
                "id": session_id,
                "name": display_name(title, prompt or latest_hook_prompt),
                "title": title,
                "status": status,
                "updated_ms": updated_ms,
                "workspace": workspace,
                "subtitle": header.get("subtitle") or (transcript or {}).get("last_text") or "",
                "unread": bool(header.get("hasUnreadMessages")),
            }
        )

    jobs.sort(key=lambda item: item.get("updated_ms") or 0, reverse=True)
    counts = {
        STATUS_WORKING: sum(1 for job in jobs if job["status"] == STATUS_WORKING),
        STATUS_NEEDS_YOU: sum(1 for job in jobs if job["status"] == STATUS_NEEDS_YOU),
        STATUS_DONE: sum(1 for job in jobs if job["status"] == STATUS_DONE),
        STATUS_FAILED: sum(1 for job in jobs if job["status"] == STATUS_FAILED),
    }
    return {
        "generated_at_ms": now_ms,
        "machine": os.environ.get("COMPUTERNAME") or os.environ.get("HOSTNAME") or "local",
        "filter": "MC-",
        "jobs": jobs,
        "counts": counts,
        "ignored": ignored,
    }


def demo_office(now_ms: int | None = None) -> dict:
    now_ms = now_ms or int(time.time() * 1000)
    jobs = [
        {
            "id": "demo-working",
            "name": "MC-relatorio-mensal",
            "title": "MC-relatorio-mensal",
            "status": STATUS_WORKING,
            "updated_ms": now_ms,
            "workspace": "exemplo",
            "subtitle": "Montando o relatório",
            "unread": False,
        },
        {
            "id": "demo-needs",
            "name": "MC-aprovacao-contrato",
            "title": "MC-aprovacao-contrato",
            "status": STATUS_NEEDS_YOU,
            "updated_ms": now_ms - 20_000,
            "workspace": "exemplo",
            "subtitle": "Aguardando sua aprovação",
            "unread": True,
        },
        {
            "id": "demo-done",
            "name": "MC-planilha-servidores",
            "title": "MC-planilha-servidores",
            "status": STATUS_DONE,
            "updated_ms": now_ms - 120_000,
            "workspace": "exemplo",
            "subtitle": "Planilha conferida",
            "unread": False,
        },
        {
            "id": "demo-failed",
            "name": "MC-envio-oficio",
            "title": "MC-envio-oficio",
            "status": STATUS_FAILED,
            "updated_ms": now_ms - 80_000,
            "workspace": "exemplo",
            "subtitle": "A execução parou com erro",
            "unread": True,
        },
    ]
    return {
        "generated_at_ms": now_ms,
        "machine": "exemplo",
        "filter": "MC-",
        "jobs": jobs,
        "counts": {
            STATUS_WORKING: 1,
            STATUS_NEEDS_YOU: 1,
            STATUS_DONE: 1,
            STATUS_FAILED: 1,
        },
        "ignored": 0,
        "demo": True,
    }
