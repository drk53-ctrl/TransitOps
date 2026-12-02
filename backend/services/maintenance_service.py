from datetime import date, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from backend.model import Maintenance, Vehicle
from backend.services.expense_service import delete_source_expense, sync_source_expense


def create_maintenance_service(db: Session, data) -> tuple[Optional[Maintenance], Optional[str]]:
    vehicle = db.query(Vehicle).filter(Vehicle.id == data.vehicle_id).first()
    if not vehicle:
        return None, "Vehicle not found."

    status = (getattr(data, "status", None) or "Pending").strip()
    if status in ("Pending", "In Progress") and vehicle.status == "On Trip":
        return None, f"Vehicle {vehicle.vehicle_number} is currently On Trip and cannot be put into maintenance."

    maintenance = Maintenance(
        vehicle_id=data.vehicle_id,
        service_type=getattr(data, "service_type", None) or "Routine Service",
        description=getattr(data, "description", None),
        service_date=getattr(data, "service_date", None) or date.today(),
        next_service_date=getattr(data, "next_service_date", None),
        cost=float(getattr(data, "cost", 0.0) or 0.0),
        status=status,
    )

    if status in ("Pending", "In Progress"):
        vehicle.status = "Maintenance"

    db.add(maintenance)
    db.flush()

    sync_source_expense(
        db=db,
        source_type="maintenance",
        source_id=maintenance.id,
        category="Maintenance",
        amount=maintenance.cost,
        expense_date=maintenance.service_date or date.today(),
        description=f"{maintenance.service_type} - {vehicle.vehicle_number}: {maintenance.description or 'Service'}",
        vehicle_id=vehicle.id,
    )

    db.commit()
    db.refresh(maintenance)
    return maintenance, None


def complete_maintenance_service(
    db: Session,
    maintenance_id: int,
    cost: Optional[float] = None,
) -> tuple[Optional[Maintenance], Optional[str]]:
    maintenance = db.query(Maintenance).filter(Maintenance.id == maintenance_id).first()
    if not maintenance:
        return None, "Maintenance record not found."

    maintenance.status = "Completed"
    if cost is not None:
        maintenance.cost = float(cost)

    vehicle = db.query(Vehicle).filter(Vehicle.id == maintenance.vehicle_id).first()
    if vehicle:
        other_open = (
            db.query(Maintenance)
            .filter(
                Maintenance.vehicle_id == vehicle.id,
                Maintenance.id != maintenance.id,
                Maintenance.status.in_(["Pending", "In Progress"]),
            )
            .first()
        )
        if not other_open and vehicle.status == "Maintenance":
            vehicle.status = "Available"

        sync_source_expense(
            db=db,
            source_type="maintenance",
            source_id=maintenance.id,
            category="Maintenance",
            amount=maintenance.cost,
            expense_date=maintenance.service_date or date.today(),
            description=f"{maintenance.service_type} - {vehicle.vehicle_number}: {maintenance.description or 'Service'}",
            vehicle_id=vehicle.id,
        )

    db.commit()
    db.refresh(maintenance)
    return maintenance, None


def delete_maintenance_service(db: Session, maintenance_id: int) -> tuple[bool, Optional[str]]:
    record = db.query(Maintenance).filter(Maintenance.id == maintenance_id).first()
    if not record:
        return False, "Maintenance record not found."

    vehicle_id = record.vehicle_id
    delete_source_expense(db, "maintenance", record.id)
    db.delete(record)
    db.flush()

    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
    if vehicle and vehicle.status == "Maintenance":
        other_open = (
            db.query(Maintenance)
            .filter(
                Maintenance.vehicle_id == vehicle_id,
                Maintenance.status.in_(["Pending", "In Progress"]),
            )
            .first()
        )
        if not other_open:
            vehicle.status = "Available"

    db.commit()
    return True, None


def get_vehicle_maintenance_service(db: Session, vehicle_id: int):
    return (
        db.query(Maintenance)
        .filter(Maintenance.vehicle_id == vehicle_id)
        .order_by(Maintenance.id.desc())
        .all()
    )


def get_pending_maintenance_service(db: Session):
    return (
        db.query(Maintenance)
        .filter(Maintenance.status.in_(["Pending", "In Progress"]))
        .order_by(Maintenance.id.desc())
        .all()
    )


def get_upcoming_service(db: Session, days: int = 30):
    today = date.today()
    limit = today + timedelta(days=days)
    return (
        db.query(Maintenance)
        .filter(
            Maintenance.next_service_date.isnot(None),
            Maintenance.next_service_date <= limit,
        )
        .order_by(Maintenance.next_service_date.asc())
        .all()
    )


def get_maintenance_alerts(db: Session, days: int = 30) -> dict:
    today = date.today()
    limit = today + timedelta(days=days)
    records = db.query(Maintenance).order_by(Maintenance.id.desc()).all()

    overdue = []
    upcoming = []
    pending = []

    for rec in records:
        if rec.status in ("Pending", "In Progress"):
            pending.append(rec)
        if rec.next_service_date:
            if rec.next_service_date < today:
                overdue.append(rec)
            elif rec.next_service_date <= limit:
                upcoming.append(rec)

    return {
        "overdue": overdue,
        "upcoming": upcoming,
        "pending": pending,
    }


def calculate_maintenance_cost(db: Session):
    records = db.query(Maintenance).all()
    total = sum(float(record.cost or 0.0) for record in records)
    return {"total_maintenance_cost": round(total, 2)}
