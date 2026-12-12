"""Scheme master + version-controlled configuration.

Rules: a version is editable only while DRAFT. Activating a version retires the
previously active one. ACTIVE/RETIRED versions are immutable, so every saved
simulation keeps pointing at the exact rules it was calculated with.
"""
from datetime import date, datetime, timezone
from typing import Optional

from fastapi import APIRouter, Body, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_permission
from app.core.database import get_db
from app.core.exceptions import AppError, Conflict, NotFound
from app.engine.policy import SchemePolicy
from app.models import ApprovalWorkflow, SchemeEligibilityRule, SchemeMaster, SchemeVersion, Simulation, User
from app.schemas import SchemeConfig, SchemeCreate, SchemeOut, SchemeUpdate, SchemeVersionCreate, SchemeVersionOut
from app.services.audit import write_audit

router = APIRouter(prefix="/schemes", tags=["schemes"])


def _rules(cfg: SchemeConfig) -> list[SchemeEligibilityRule]:
    rules = [SchemeEligibilityRule(rule_type="PRODUCT", rule_value=p) for p in cfg.eligible_products]
    rules += [SchemeEligibilityRule(rule_type="STATE", rule_value=s) for s in cfg.eligible_states]
    rules += [SchemeEligibilityRule(rule_type="BRANCH", rule_value=b) for b in cfg.eligible_branches]
    rules += [SchemeEligibilityRule(rule_type="COMPONENT", rule_value=c) for c in cfg.eligible_components]
    if cfg.dpd_min is not None:
        rules.append(SchemeEligibilityRule(rule_type="DPD_MIN", rule_value=str(cfg.dpd_min)))
    if cfg.dpd_max is not None:
        rules.append(SchemeEligibilityRule(rule_type="DPD_MAX", rule_value=str(cfg.dpd_max)))
    if cfg.min_pos is not None:
        rules.append(SchemeEligibilityRule(rule_type="POS_MIN", rule_value=str(cfg.min_pos)))
    if cfg.min_emis_pending is not None:
        rules.append(SchemeEligibilityRule(rule_type="EMIS_PENDING_MIN", rule_value=str(cfg.min_emis_pending)))
    return rules


def _validate_for_engine(scheme_type: str, cfg: SchemeConfig) -> dict:
    data = cfg.model_dump(mode="json")
    if scheme_type == "RESCHEDULING" and data["eligible_components"]:
        raise AppError("Rescheduling schemes cannot capitalise overdue components", "INVALID_SCHEME_CONFIG", 422)
    SchemePolicy.from_config(scheme_type, data)  # raises EngineError if the engine cannot use it
    return data


@router.get("", response_model=list[SchemeOut])
def list_schemes(scheme_type: Optional[str] = None, db: Session = Depends(get_db),
                 _: User = Depends(get_current_user)):
    q = select(SchemeMaster).where(SchemeMaster.is_deleted.is_(False))
    if scheme_type:
        q = q.where(SchemeMaster.scheme_type == scheme_type)
    return db.scalars(q.order_by(SchemeMaster.name)).unique().all()


@router.get("/active-versions")
def active_versions(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    today = date.today()
    rows = db.scalars(select(SchemeVersion).join(SchemeMaster).where(
        SchemeVersion.status == "ACTIVE", SchemeMaster.is_active.is_(True), SchemeMaster.is_deleted.is_(False))).all()
    return [{"id": v.id, "scheme_id": v.scheme_id, "scheme_code": v.scheme.code, "scheme_name": v.scheme.name,
             "scheme_type": v.scheme.scheme_type, "version_no": v.version_no, "config": v.config,
             "currently_valid": (not v.config.get("valid_from") or date.fromisoformat(v.config["valid_from"]) <= today)
             and (not v.config.get("valid_to") or date.fromisoformat(v.config["valid_to"]) >= today)}
            for v in rows]


@router.post("", response_model=SchemeOut, status_code=201)
def create_scheme(data: SchemeCreate, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("scheme:manage"))):
    if db.scalar(select(SchemeMaster).where(SchemeMaster.code == data.code)):
        raise Conflict("Scheme code already exists")
    cfg = _validate_for_engine(data.scheme_type, data.config)
    s = SchemeMaster(code=data.code, name=data.name, scheme_type=data.scheme_type, description=data.description)
    db.add(s)
    db.flush()
    v = SchemeVersion(scheme_id=s.id, version_no=1, status="DRAFT", config=cfg, change_note=data.change_note or "Initial version",
                      created_by=user.id, effective_from=data.config.valid_from, effective_to=data.config.valid_to)
    v.eligibility_rules = _rules(data.config)
    db.add(v)
    db.flush()
    write_audit(db, "SCHEME_CREATED", user, "scheme", s.id, new={"code": s.code, "config": cfg}, request=request)
    db.refresh(s)
    return s


@router.put("/{scheme_id}", response_model=SchemeOut)
def update_scheme(scheme_id: int, data: SchemeUpdate, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("scheme:manage"))):
    """Edit name/description only. Rules live in versions and change through a new version."""
    s = db.get(SchemeMaster, scheme_id)
    if not s or s.is_deleted:
        raise NotFound("Scheme")
    old = {"name": s.name, "description": s.description}
    s.name, s.description = data.name.strip(), (data.description or "").strip() or None
    write_audit(db, "SCHEME_UPDATED", user, "scheme", s.id, old, {"name": s.name, "description": s.description}, request)
    db.flush()
    db.refresh(s)
    return s


@router.post("/{scheme_id}/versions", response_model=SchemeVersionOut, status_code=201)
def new_version(scheme_id: int, data: SchemeVersionCreate, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_permission("scheme:manage"))):
    s = db.get(SchemeMaster, scheme_id)
    if not s or s.is_deleted:
        raise NotFound("Scheme")
    if any(v.status == "DRAFT" for v in s.versions):
        raise Conflict("A draft version already exists; edit or activate it first")
    cfg = _validate_for_engine(s.scheme_type, data.config)
    n = (db.scalar(select(func.max(SchemeVersion.version_no)).where(SchemeVersion.scheme_id == s.id)) or 0) + 1
    v = SchemeVersion(scheme_id=s.id, version_no=n, status="DRAFT", config=cfg, change_note=data.change_note,
                      created_by=user.id, effective_from=data.config.valid_from, effective_to=data.config.valid_to)
    v.eligibility_rules = _rules(data.config)
    db.add(v)
    db.flush()
    write_audit(db, "SCHEME_VERSION_CREATED", user, "scheme_version", v.id,
                new={"scheme": s.code, "version": n, "config": cfg, "note": data.change_note}, request=request)
    return v


@router.put("/versions/{version_id}", response_model=SchemeVersionOut)
def edit_draft(version_id: int, data: SchemeVersionCreate, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_permission("scheme:manage"))):
    v = db.get(SchemeVersion, version_id)
    if not v:
        raise NotFound("Scheme version")
    if v.status != "DRAFT":
        raise AppError("Only DRAFT versions can be edited; create a new version instead", "IMMUTABLE_VERSION", 409)
    old = v.config
    v.config = _validate_for_engine(v.scheme.scheme_type, data.config)
    v.change_note = data.change_note
    v.effective_from, v.effective_to = data.config.valid_from, data.config.valid_to
    v.eligibility_rules = _rules(data.config)
    write_audit(db, "SCHEME_VERSION_EDITED", user, "scheme_version", v.id, {"config": old}, {"config": v.config}, request)
    return v


@router.post("/versions/{version_id}/activate", response_model=SchemeVersionOut)
def activate(version_id: int, request: Request, db: Session = Depends(get_db),
             user: User = Depends(require_permission("scheme:manage"))):
    v = db.get(SchemeVersion, version_id)
    if not v:
        raise NotFound("Scheme version")
    if v.status != "DRAFT":
        raise AppError("Only DRAFT versions can be activated", "INVALID_STATE", 409)
    now = datetime.now(timezone.utc)
    for other in v.scheme.versions:
        if other.status == "ACTIVE":
            other.status, other.effective_to = "RETIRED", other.effective_to or now.date()
    v.status, v.activated_by, v.activated_at = "ACTIVE", user.id, now
    write_audit(db, "SCHEME_VERSION_ACTIVATED", user, "scheme_version", v.id,
                new={"scheme": v.scheme.code, "version": v.version_no}, request=request)
    return v


@router.post("/{scheme_id}/status")
def set_status(scheme_id: int, request: Request, is_active: bool = Body(..., embed=True),
               db: Session = Depends(get_db), user: User = Depends(require_permission("scheme:manage"))):
    s = db.get(SchemeMaster, scheme_id)
    if not s:
        raise NotFound("Scheme")
    old = s.is_active
    s.is_active = is_active
    write_audit(db, "SCHEME_STATUS_CHANGED", user, "scheme", s.id, {"is_active": old}, {"is_active": is_active}, request)
    return {"id": s.id, "is_active": s.is_active}


# Proposals in these states are still moving through approval and need their scheme.
OPEN_WORKFLOW_STATES = ("SUBMITTED", "UNDER_REVIEW", "APPROVED", "COMMUNICATED")


@router.delete("/{scheme_id}")
def delete_scheme(scheme_id: int, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("scheme:manage"))):
    """Soft delete: the scheme disappears from lists and can no longer be used for new
    simulations, but its versions stay so saved simulations keep their exact rules."""
    s = db.get(SchemeMaster, scheme_id)
    if not s or s.is_deleted:
        raise NotFound("Scheme")
    open_count = db.scalar(
        select(func.count(Simulation.id))
        .join(SchemeVersion, Simulation.scheme_version_id == SchemeVersion.id)
        .join(ApprovalWorkflow, ApprovalWorkflow.simulation_id == Simulation.id)
        .where(SchemeVersion.scheme_id == s.id, Simulation.is_deleted.is_(False),
               ApprovalWorkflow.current_status.in_(OPEN_WORKFLOW_STATES))) or 0
    if open_count:
        raise Conflict(f"Scheme has {open_count} proposal(s) in approval; finish or reject them before deleting")
    old = {"code": s.code, "is_active": s.is_active}
    s.is_deleted, s.is_active = True, False
    write_audit(db, "SCHEME_DELETED", user, "scheme", s.id, old, {"is_deleted": True}, request)
    return {"id": s.id, "is_deleted": True}
