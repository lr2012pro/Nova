from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import select

from ..db import get_db
from ..models import UpdateJob, User
from ..schemas import UpdateRequest, UpdateJobOut
from ..auth import get_current_user
from ..updates import build_update_plan, schedule_for_overnight
from ..config import settings

router = APIRouter(prefix="/v1/updates", tags=["updates"])


@router.post("", response_model=UpdateJobOut)
def create_update_job(payload: UpdateRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    plan = build_update_plan(payload.action, payload.note)
    status = "planned"
    scheduled_for = None
    approved = False
    requires_approval = settings.update_approval_required

    if payload.action == "schedule_overnight":
        scheduled_for = schedule_for_overnight()
        status = "scheduled" if not requires_approval else "awaiting_approval"
        plan["scheduled_for"] = scheduled_for
        plan["note_window"] = "Scheduled for 04:00 local window; no reboot/privileged action performed by this endpoint."

    if payload.action == "check":
        # Mark checks as "reported" (control-plane only) without claiming system access.
        for c in plan["checks"]:
            c["status"] = "manual_or_integration_required"
        plan["summary"] = "Update check recorded. Actual app/backend/AOSP checks require configured deployment feeds and/or privileged device integration."
        status = "completed"

    if payload.action == "status":
        # return latest job instead of creating noise; but keep simple by creating a status record
        last = db.scalar(select(UpdateJob).where(UpdateJob.user_id == user.id).order_by(UpdateJob.created_at.desc()))
        if last:
            return last
        plan["summary"] = "No update jobs yet."
        status = "completed"

    job = UpdateJob(
        user_id=user.id,
        requested_action=payload.action,
        status=status,
        plan=plan,
        result={"message": "Recorded. No privileged device changes executed."},
        requires_approval=requires_approval,
        approved=approved,
        scheduled_for=scheduled_for,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


@router.get("", response_model=list[UpdateJobOut])
def list_jobs(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return db.scalars(select(UpdateJob).where(UpdateJob.user_id == user.id).order_by(UpdateJob.created_at.desc()).limit(50)).all()


@router.post("/{job_id}/approve", response_model=UpdateJobOut)
def approve_job(job_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    job = db.get(UpdateJob, job_id)
    if not job or job.user_id != user.id:
        raise HTTPException(status_code=404, detail="Update job not found")
    job.approved = True
    if job.status == "awaiting_approval":
        job.status = "scheduled"
    job.result = {**(job.result or {}), "approved_at": datetime.utcnow().isoformat() + "Z"}
    db.commit()
    db.refresh(job)
    return job
