"""Bulk (portfolio) simulation API and the organisation's saved loan-selection criteria."""
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import branch_scope, require_permission
from app.core.database import get_db
from app.core.exceptions import Conflict, Forbidden, NotFound
from app.models import SimulationBatch, SimulationBatchItem, SimulationCriteriaPreset, User
from app.schemas import BatchCreate, BatchItemsAction, CriteriaPresetIn, LoanCriteria
from app.services import batch_simulations as svc
from app.services.audit import write_audit

router = APIRouter(tags=["bulk simulation"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
BULK = "simulation:bulk"


@router.get("/simulation-batches/filter-options")
def filter_options(db: Session = Depends(get_db), user: User = Depends(require_permission(BULK))):
    """Values present in the loan book for the criteria dropdowns (manufacturers, NPA flags, ...)."""
    return svc.filter_options(db, branch_scope(user))


@router.post("/simulation-batches/match")
def match(criteria: LoanCriteria, db: Session = Depends(get_db), user: User = Depends(require_permission(BULK))):
    """Live preview of the criteria: number of loans, total POS / overdue, DPD mix and the first few loans."""
    return svc.match_summary(db, criteria, branch_scope(user))


@router.post("/simulation-batches", status_code=202)
def create(data: BatchCreate, request: Request, background: BackgroundTasks, db: Session = Depends(get_db),
           user: User = Depends(require_permission(BULK, "simulation:create"))):
    """Queue a bulk simulation. It runs in the background; poll GET /simulation-batches/{id} for progress."""
    batch = svc.create_batch(db, data, user, branch_scope(user))
    write_audit(db, "BATCH_SIMULATION_CREATED", user, "simulation_batch", batch.id,
                new={"ref": batch.batch_ref, "loans": batch.total_loans, "scheme_mode": batch.scheme_mode,
                     "scheme_version_ids": batch.scheme_version_ids, "criteria": batch.criteria,
                     "params": batch.params}, request=request)
    db.commit()
    background.add_task(svc.run_batch, batch.id)
    return svc.batch_out(db, batch)


@router.get("/simulation-batches")
def list_batches(page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100), mine: bool = False,
                 db: Session = Depends(get_db), user: User = Depends(require_permission(BULK))):
    q = select(SimulationBatch)
    if mine or branch_scope(user) is not None:
        q = q.where(SimulationBatch.created_by == user.id)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.scalars(q.order_by(SimulationBatch.id.desc()).limit(page_size).offset((page - 1) * page_size)).unique().all()
    return {"total": total, "page": page, "page_size": page_size, "items": [svc.batch_out(db, b) for b in rows]}


@router.get("/simulation-batches/{batch_id}")
def detail(batch_id: int, db: Session = Depends(get_db), user: User = Depends(require_permission(BULK))):
    return svc.batch_out(db, svc.get_batch(db, batch_id, user, branch_scope(user)))


@router.get("/simulation-batches/{batch_id}/summary")
def batch_summary(batch_id: int, db: Session = Depends(get_db), user: User = Depends(require_permission(BULK))):
    scope = branch_scope(user)
    return svc.summary(db, svc.get_batch(db, batch_id, user, scope), scope)


@router.get("/simulation-batches/{batch_id}/items")
def items(batch_id: int, page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
          outcome: Optional[str] = Query(None, pattern="^(ELIGIBLE|INELIGIBLE|ERROR)$"),
          search: Optional[str] = Query(None, max_length=60), dpd: Optional[list[str]] = Query(None, max_length=10),
          scheme_version_id: Optional[list[int]] = Query(None, max_length=50), saved: Optional[bool] = None,
          reason: Optional[str] = Query(None, max_length=60, pattern="^[A-Z_]+$"),
          branch: Optional[list[str]] = Query(None, max_length=500),
          db: Session = Depends(get_db), user: User = Depends(require_permission(BULK))):
    """dpd, scheme_version_id and branch take several values as repeated parameters (branch=A&branch=B)."""
    scope = branch_scope(user)
    b = svc.get_batch(db, batch_id, user, scope)
    q = svc.items_query(b, scope, outcome, search, dpd, scheme_version_id, saved, reason, branch)
    total = db.scalar(select(func.count()).select_from(q.order_by(None).subquery()))
    rows = db.scalars(q.limit(page_size).offset((page - 1) * page_size)).unique().all()
    sims = svc.sims_for(db, list(rows))
    return {"total": total, "page": page, "page_size": page_size, "items": [svc.item_out(i, sims) for i in rows]}


@router.get("/simulation-batches/{batch_id}/items/{item_id}")
def item_detail(batch_id: int, item_id: int, db: Session = Depends(get_db),
                user: User = Depends(require_permission(BULK))):
    """One loan's full result (comparison, explanation, schedules), recomputed from the live loan."""
    scope = branch_scope(user)
    b = svc.get_batch(db, batch_id, user, scope)
    item = db.get(SimulationBatchItem, item_id)
    if not item or item.batch_id != b.id or (scope is not None and item.branch_id not in scope):
        raise NotFound("Bulk simulation item")
    return svc.item_preview(db, item)


@router.get("/simulation-batches/{batch_id}/export.xlsx")
def export(batch_id: int, request: Request, db: Session = Depends(get_db),
           user: User = Depends(require_permission(BULK))):
    scope = branch_scope(user)
    b = svc.get_batch(db, batch_id, user, scope)
    data = svc.export_xlsx(db, b, scope)
    write_audit(db, "BATCH_SIMULATION_EXPORTED", user, "simulation_batch", b.id, new={"ref": b.batch_ref}, request=request)
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{b.batch_ref}.xlsx"'})


@router.post("/simulation-batches/{batch_id}/promote")
def promote(batch_id: int, data: BatchItemsAction, request: Request, db: Session = Depends(get_db),
            user: User = Depends(require_permission(BULK, "simulation:create"))):
    """Save eligible results as DRAFT proposals (at most BATCH_ACTION_LIMIT per call; repeat while remaining > 0)."""
    scope = branch_scope(user)
    b = svc.get_batch(db, batch_id, user, scope)
    return svc.promote(db, b, data, user, scope, request)


@router.post("/simulation-batches/{batch_id}/submit")
def submit(batch_id: int, data: BatchItemsAction, request: Request, db: Session = Depends(get_db),
           user: User = Depends(require_permission(BULK))):
    """Submit the batch's saved DRAFT proposals to the checker (normal workflow rules apply to each)."""
    scope = branch_scope(user)
    b = svc.get_batch(db, batch_id, user, scope)
    return svc.submit(db, b, data, user, scope, request)


# ------------------------------------------------------------------ saved criteria (organisation-wide)

def _preset_out(p: SimulationCriteriaPreset, user: User) -> dict:
    return {"id": p.id, "name": p.name, "description": p.description, "criteria": p.criteria,
            "created_by": p.creator.full_name, "created_by_id": p.created_by,
            "created_at": p.created_at.isoformat() if p.created_at else None,
            "updated_at": p.updated_at.isoformat() if p.updated_at else None,
            "can_edit": _can_edit(p, user)}


def _can_edit(p: SimulationCriteriaPreset, user: User) -> bool:
    return p.created_by == user.id or user.role.code == "ADMIN"


def _name_taken(db: Session, name: str, exclude_id: Optional[int] = None) -> bool:
    q = select(SimulationCriteriaPreset.id).where(func.lower(SimulationCriteriaPreset.name) == name.strip().lower(),
                                                  SimulationCriteriaPreset.is_deleted.is_(False))
    if exclude_id:
        q = q.where(SimulationCriteriaPreset.id != exclude_id)
    return db.scalar(q.limit(1)) is not None


def _get_preset(db: Session, preset_id: int) -> SimulationCriteriaPreset:
    p = db.get(SimulationCriteriaPreset, preset_id)
    if not p or p.is_deleted:
        raise NotFound("Saved criteria")
    return p


@router.get("/simulation-criteria-presets")
def list_presets(db: Session = Depends(get_db), user: User = Depends(require_permission(BULK))):
    rows = db.scalars(select(SimulationCriteriaPreset).where(SimulationCriteriaPreset.is_deleted.is_(False))
                      .order_by(func.lower(SimulationCriteriaPreset.name))).unique().all()
    return [_preset_out(p, user) for p in rows]


@router.post("/simulation-criteria-presets", status_code=201)
def create_preset(data: CriteriaPresetIn, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_permission(BULK))):
    if _name_taken(db, data.name):
        raise Conflict(f"Saved criteria named '{data.name.strip()}' already exist")
    p = SimulationCriteriaPreset(name=data.name.strip(), description=(data.description or "").strip() or None,
                                 criteria=data.criteria.model_dump(mode="json", exclude_defaults=True), created_by=user.id)
    db.add(p)
    db.flush()
    write_audit(db, "CRITERIA_PRESET_CREATED", user, "criteria_preset", p.id,
                new={"name": p.name, "criteria": p.criteria}, request=request)
    db.refresh(p)
    return _preset_out(p, user)


@router.put("/simulation-criteria-presets/{preset_id}")
def update_preset(preset_id: int, data: CriteriaPresetIn, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_permission(BULK))):
    p = _get_preset(db, preset_id)
    if not _can_edit(p, user):
        raise Forbidden("Only the person who saved these criteria (or an administrator) can change them")
    if _name_taken(db, data.name, p.id):
        raise Conflict(f"Saved criteria named '{data.name.strip()}' already exist")
    old = {"name": p.name, "criteria": p.criteria}
    p.name, p.description = data.name.strip(), (data.description or "").strip() or None
    p.criteria = data.criteria.model_dump(mode="json", exclude_defaults=True)
    db.flush()
    write_audit(db, "CRITERIA_PRESET_UPDATED", user, "criteria_preset", p.id, old,
                {"name": p.name, "criteria": p.criteria}, request)
    return _preset_out(p, user)


@router.delete("/simulation-criteria-presets/{preset_id}", status_code=204)
def delete_preset(preset_id: int, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_permission(BULK))):
    p = _get_preset(db, preset_id)
    if not _can_edit(p, user):
        raise Forbidden("Only the person who saved these criteria (or an administrator) can delete them")
    p.is_deleted = True
    write_audit(db, "CRITERIA_PRESET_DELETED", user, "criteria_preset", p.id, {"name": p.name}, None, request)
    return Response(status_code=204)
