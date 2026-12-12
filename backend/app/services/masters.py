"""Settings masters shared by several modules."""
from typing import Optional

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import State, User
from app.services.audit import write_audit


def ensure_state(db: Session, user: Optional[User], name: str, source: str, request: Optional[Request] = None) -> str:
    """Makes sure a branch's state is in the State master (adds or restores it) and returns the master's
    spelling, so 'MAHARASHTRA' on an upload is stored as the existing 'Maharashtra'."""
    name = " ".join((name or "").split())
    if not name:
        return name
    s = db.scalar(select(State).where(func.lower(State.name) == name.lower()))
    if s and not s.is_deleted:
        return s.name
    if s:
        s.is_deleted = False
    else:
        s = State(name=name)
        db.add(s)
    db.flush()
    write_audit(db, "STATE_CREATED", user, "state", s.id, new={"name": s.name, "source": source}, request=request)
    return s.name
