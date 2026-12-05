from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.auth import get_current_user, require_roles
from backend.database import get_db
from backend.model import Maintenance, User, Vehicle
from backend.schemas import MaintenanceCreate, MaintenanceOut, MaintenanceUpdate
from backend.services.expense_service import sync_source_expense
from backend.services.maintenance_service import (
    complete_maintenance_service,
    create_maintenance_service,
    delete_maintenance_service,
    get_maintenance_alerts,
    get_pending_maintenance_service,
    get_upcoming_service,
    get_vehicle_maintenance_service,
)

router = APIRouter(
    prefix="/api/maintenance",
    tags=["Maintenance"],
)


@router.get("", response_model=list[MaintenanceOut])
def get_maintenance(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return db.query(Maintenance).order_by(Maintenance.id.desc()).all()


@router.get("/status/pending", response_model=list[MaintenanceOut])
def pending_maintenance(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return get_pending_maintenance_service(db)


@router.get("/status/completed", response_model=list[MaintenanceOut])
def completed_maintenance(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return (
        db.query(Maintenance)
        .filter(Maintenance.status == "Completed")
        .order_by(Maintenance.id.desc())
        .all()
    )


@router.get("/upcoming", response_model=list[MaintenanceOut])
def upcoming_maintenance(
    days: int = 30,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return get_upcoming_service(db, days=days)


@router.get("/alerts")
def maintenance_alerts(
    days: int = 30,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    alerts = get_maintenance_alerts(db, days=days)
    return {
        "overdue": [MaintenanceOut.model_validate(r) for r in alerts["overdue"]],
        "upcoming": [MaintenanceOut.model_validate(r) for r in alerts["upcoming"]],
        "pending": [MaintenanceOut.model_validate(r) for r in alerts["pending"]],
    }


@router.get("/vehicle/{vehicle_id}", response_model=list[MaintenanceOut])
def vehicle_maintenance_history(
    vehicle_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
    if not vehicle:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    return get_vehicle_maintenance_service(db, vehicle_id)


@router.get("/{maintenance_id}", response_model=MaintenanceOut)
def get_maintenance_record(
    maintenance_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    record = db.query(Maintenance).filter(Maintenance.id == maintenance_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Maintenance record not found")
    return record


@router.post("", response_model=MaintenanceOut)
def create_maintenance(
    data: MaintenanceCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    record, err = create_maintenance_service(db, data)
    if err:
        status_code = 404 if err == "Vehicle not found." else 400
        raise HTTPException(status_code=status_code, detail=err)
    return record


@router.post("/{maintenance_id}/complete", response_model=MaintenanceOut)
def complete_maintenance(
    maintenance_id: int,
    cost: Optional[float] = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    record, err = complete_maintenance_service(db, maintenance_id, cost=cost)
    if err:
        raise HTTPException(status_code=404, detail=err)
    return record


@router.put("/{maintenance_id}", response_model=MaintenanceOut)
def update_maintenance(
    maintenance_id: int,
    data: MaintenanceUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    record = db.query(Maintenance).filter(Maintenance.id == maintenance_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Maintenance record not found")

    values = data.model_dump(exclude_unset=True)
    vehicle = db.query(Vehicle).filter(Vehicle.id == record.vehicle_id).first()
    next_status = values.get("status", record.status)
    if vehicle and next_status in ("Pending", "In Progress") and vehicle.status == "On Trip":
        raise HTTPException(
            status_code=400,
            detail=f"Vehicle {vehicle.vehicle_number} is currently On Trip and cannot be put into maintenance.",
        )

    for key, value in values.items():
        setattr(record, key, value)

    if vehicle:
        if record.status in ("Pending", "In Progress"):
            vehicle.status = "Maintenance"
        elif record.status == "Completed":
            other_open = (
                db.query(Maintenance)
                .filter(
                    Maintenance.vehicle_id == vehicle.id,
                    Maintenance.id != record.id,
                    Maintenance.status.in_(["Pending", "In Progress"]),
                )
                .first()
            )
            if not other_open and vehicle.status == "Maintenance":
                vehicle.status = "Available"

        sync_source_expense(
            db=db,
            source_type="maintenance",
            source_id=record.id,
            category="Maintenance",
            amount=record.cost,
            expense_date=record.service_date or date.today(),
            description=f"{record.service_type} - {vehicle.vehicle_number}: {record.description or 'Service'}",
            vehicle_id=vehicle.id,
        )

    db.commit()
    db.refresh(record)
    return record


@router.delete("/{maintenance_id}")
def delete_maintenance(
    maintenance_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    ok, err = delete_maintenance_service(db, maintenance_id)
    if not ok:
        raise HTTPException(status_code=404, detail=err)
    return {"message": "Maintenance record deleted successfully."}
