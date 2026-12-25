from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import DeviceActionReport, Conversation, User
from ..schemas import DevicePlanRequest, DevicePlanOut, DeviceReportIn, DeviceReportOut
from ..auth import get_current_user
from ..device import plan_for_goal

router = APIRouter(prefix="/v1/device", tags=["device"])


@router.post("/plan", response_model=DevicePlanOut)
def create_plan(payload: DevicePlanRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if payload.conversation_id:
        convo = db.get(Conversation, payload.conversation_id)
        if not convo or convo.user_id != user.id:
            raise HTTPException(status_code=404, detail="Conversation not found")
    plan = plan_for_goal(payload.goal)
    return plan


@router.post("/report", response_model=DeviceReportOut)
def report(payload: DeviceReportIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if payload.conversation_id:
        convo = db.get(Conversation, payload.conversation_id)
        if not convo or convo.user_id != user.id:
            raise HTTPException(status_code=404, detail="Conversation not found")
    row = DeviceActionReport(
        user_id=user.id,
        conversation_id=payload.conversation_id,
        action_plan=payload.plan,
        status=payload.status,
        result=payload.result,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row
