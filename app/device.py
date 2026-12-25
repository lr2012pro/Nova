from __future__ import annotations
from typing import List
from .schemas import DeviceAction, DevicePlanOut


SAFE_PACKAGES = {
    "notes": "com.android.notes",
    "settings": "com.android.settings",
    "chrome": "com.android.chrome",
    "messages": "com.google.android.apps.messaging",
}


def plan_for_goal(goal: str) -> DevicePlanOut:
    g = (goal or "").strip()
    lower = g.lower()
    actions: List[DeviceAction] = []
    notes = [
        "Actions are structured and validated. No arbitrary shell commands are allowed.",
        "Android client must confirm permissions and user intent before execution.",
    ]
    requires_confirmation = False

    # Simple deterministic planner for common requests. Real model can replace/augment this.
    if "note" in lower and ("tomato" in lower or "search" in lower or "look for" in lower):
        query = _extract_query(g) or "tomato soup"
        actions = [
            DeviceAction(type="speak_status", label="Opening Notes"),
            DeviceAction(type="open_app", target="Notes", package=SAFE_PACKAGES["notes"]),
            DeviceAction(type="wait", seconds=1.0, label="Waiting for Notes"),
            DeviceAction(type="speak_status", label="Searching"),
            DeviceAction(type="search_notes", target="Notes", query=query),
            DeviceAction(type="wait", seconds=1.0, label="Opening result"),
            DeviceAction(type="open_note_result", target="Notes", query=query),
            DeviceAction(type="speak_status", label="Finished"),
            DeviceAction(type="report", label="Report result"),
        ]
        summary = f"Open Notes, search for '{query}', and open the matching result."
    elif lower.startswith("open settings") or "open settings" in lower:
        actions = [
            DeviceAction(type="speak_status", label="Opening Settings"),
            DeviceAction(type="open_settings", target="Settings"),
            DeviceAction(type="speak_status", label="Finished"),
        ]
        summary = "Open Android Settings."
    elif "chrome" in lower or "browser" in lower:
        actions = [
            DeviceAction(type="speak_status", label="Opening Chrome"),
            DeviceAction(type="open_app", target="Chrome", package=SAFE_PACKAGES["chrome"]),
            DeviceAction(type="speak_status", label="Finished"),
        ]
        summary = "Open Chrome."
    else:
        # Safe fallback: no device action, just report.
        actions = [
            DeviceAction(type="speak_status", label="No safe device action planned"),
            DeviceAction(type="report", label="Needs clarification", requires_confirmation=False),
        ]
        summary = "No safe automated device action was confidently identified. Ask user to clarify."
        notes.append("Unknown/high-risk requests are not auto-executed.")

    # Mark sensitive actions (none in this minimal set, but keep hook explicit)
    for a in actions:
        if a.requires_confirmation:
            requires_confirmation = True

    plan_id = f"plan_{abs(hash(g)) % 10_000_000}"
    return DevicePlanOut(
        plan_id=plan_id,
        goal=g,
        summary=summary,
        actions=actions,
        requires_confirmation=requires_confirmation,
        notes=notes,
    )


def _extract_query(goal: str) -> str:
    g = goal.strip()
    markers = ["look for", "search for", "find", "search"]
    lower = g.lower()
    for m in markers:
        if m in lower:
            idx = lower.rfind(m) + len(m)
            q = g[idx:].strip(" .:!?\"'")
            # trim common tail
            for tail in [" in notes", " in my notes", " in the notes app"]:
                if q.lower().endswith(tail):
                    q = q[: -len(tail)].strip()
            if q:
                return q[:120]
    # fallback: use nouns after 'recipe' context
    if "tomato soup" in lower:
        return "tomato soup"
    return ""
