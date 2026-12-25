from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import MemoryItem, User
from ..schemas import MemoryIn, MemoryOut
from ..auth import get_current_user
from ..memory import list_memories, remember

router = APIRouter(prefix="/v1/memories", tags=["memories"])


@router.get("", response_model=list[MemoryOut])
def get_memories(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return list_memories(db, user.id)


@router.post("", response_model=MemoryOut)
def upsert_memory(payload: MemoryIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = remember(db, user.id, payload.key, payload.value)
    if not row:
        raise HTTPException(status_code=400, detail="Key and value must not be empty")
    return row


@router.delete("/{memory_id}")
def delete_memory(memory_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.get(MemoryItem, memory_id)
    if not row or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Memory not found")
    db.delete(row)
    db.commit()
    return {"ok": True, "id": memory_id}
