from __future__ import annotations
from datetime import datetime, timedelta
from .config import settings


def build_update_plan(action: str, note: str = "") -> dict:
    now = datetime.utcnow().isoformat() + "Z"
    window = f"{settings.update_window_hour:02d}:{settings.update_window_minute:02d} local"
    return {
        "generated_at": now,
        "action": action,
        "note": note,
        "checks": [
            {"name": "nova_app_update", "status": "pending", "detail": "Check APK/app version feed (configured by deployment)."},
            {"name": "backend_update", "status": "pending", "detail": "Check backend source/dependency updates."},
            {"name": "aosp_security_update", "status": "pending", "detail": "Check device/OEM/AOSP update availability via approved system integration; not available on ordinary Android app."},
            {"name": "compatibility", "status": "pending", "detail": "Review API/schema/device compatibility before applying."},
        ],
        "pipeline": [
            "Backup current backend DB/config and app artifacts",
            "Run tests and health checks",
            "Build updated backend/app artifacts in controlled pipeline",
            "Prepare deployment (staged)",
            "Apply approved updates in maintenance window",
            "Run post-update health checks",
            "Rollback automatically on failure",
        ],
        "safeguards": {
            "backups": True,
            "health_checks": True,
            "rollback_on_failure": True,
            "requires_approval": settings.update_approval_required,
            "no_interrupt_active_operations": True,
            "no_privileged_os_bypass": True,
            "reboot_policy": "Only when OS permits and update is explicitly approved; ordinary Android apps cannot silently reboot devices.",
        },
        "schedule_window": window,
        "components": {
            "backend": "separately updatable",
            "android_apk": "separately updatable",
            "aosp_firmware": "separately updatable; requires system/OEM integration",
        },
    }


def schedule_for_overnight(now: datetime | None = None) -> str:
    now = now or datetime.now()
    target = now.replace(hour=settings.update_window_hour, minute=settings.update_window_minute, second=0, microsecond=0)
    if target <= now:
        target = target + timedelta(days=1)
    return target.isoformat()
