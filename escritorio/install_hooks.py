"""Instala os hooks de usuário do escritório MC, sem apagar hooks já existentes."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE_HOOK = ROOT / "hooks" / "mc-office.ps1"
CURSOR_HOME = Path.home() / ".cursor"
HOOKS_DIR = CURSOR_HOME / "hooks"
HOOKS_JSON = CURSOR_HOME / "hooks.json"
EVENTS = (
    "sessionStart",
    "beforeSubmitPrompt",
    "preToolUse",
    "afterAgentResponse",
    "stop",
    "sessionEnd",
)


def command_for(event: str) -> str:
    script = HOOKS_DIR / "mc-office.ps1"
    return (
        "powershell -NoProfile -ExecutionPolicy Bypass -File "
        f'"{script}" -Event {event}'
    )


def already_installed(entries: list) -> bool:
    for entry in entries:
        command = str((entry or {}).get("command") or "")
        if "mc-office.ps1" in command:
            return True
    return False


def main() -> None:
    HOOKS_DIR.mkdir(parents=True, exist_ok=True)
    (CURSOR_HOME / "mc-office").mkdir(parents=True, exist_ok=True)
    shutil.copy2(SOURCE_HOOK, HOOKS_DIR / "mc-office.ps1")

    data = {"version": 1, "hooks": {}}
    if HOOKS_JSON.exists():
        try:
            data = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {"version": 1, "hooks": {}}
    data.setdefault("version", 1)
    hooks = data.setdefault("hooks", {})
    for event in EVENTS:
        entries = list(hooks.get(event) or [])
        if not already_installed(entries):
            entries.append({"command": command_for(event), "timeout": 10})
        hooks[event] = entries
    HOOKS_JSON.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Hooks instalados em {HOOKS_JSON}")


if __name__ == "__main__":
    main()
