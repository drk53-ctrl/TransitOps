from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.auth import get_current_user, require_roles
from backend.database import get_db
from backend.model import Expense, Trip, User, Vehicle
from backend.schemas import ExpenseCreate, ExpenseOut, ExpenseUpdate
from backend.services.expense_service import get_expense_breakdown

router = APIRouter(
    prefix="/api/expenses",
    tags=["Expenses"],
)


@router.get("", response_model=list[ExpenseOut])
def get_expenses(
    category: Optional[str] = None,
    vehicle_id: Optional[int] = None,
    limit: Optional[int] = None,
    offset: int = 0,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    query = db.query(Expense)
    if category and category != "All":
        query = query.filter(Expense.category == category)
    if vehicle_id is not None:
        query = query.filter(Expense.vehicle_id == vehicle_id)
    query = query.order_by(Expense.date.desc(), Expense.id.desc())
    if offset > 0:
        query = query.offset(offset)
    if limit is not None and limit > 0:
        query = query.limit(limit)
    return query.all()


@router.get("/summary")
def expenses_summary(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return get_expense_breakdown(db)


@router.get("/{expense_id}", response_model=ExpenseOut)
def get_expense(
    expense_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    expense = db.query(Expense).filter(Expense.id == expense_id).first()
    if not expense:
        raise HTTPException(status_code=404, detail="Expense record not found")
    return expense


@router.post("", response_model=ExpenseOut)
def create_expense(
    data: ExpenseCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    if data.vehicle_id is not None:
        vehicle = db.query(Vehicle).filter(Vehicle.id == data.vehicle_id).first()
        if not vehicle:
            raise HTTPException(status_code=404, detail="Vehicle not found")
    if data.trip_id is not None:
        trip = db.query(Trip).filter(Trip.id == data.trip_id).first()
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found")

    payload = data.model_dump()
    if not payload.get("date"):
        payload["date"] = date.today()
    payload["source_type"] = "manual"

    expense = Expense(**payload)
    db.add(expense)
    db.commit()
    db.refresh(expense)
    return expense


@router.put("/{expense_id}", response_model=ExpenseOut)
def update_expense(
    expense_id: int,
    data: ExpenseUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    expense = db.query(Expense).filter(Expense.id == expense_id).first()
    if not expense:
        raise HTTPException(status_code=404, detail="Expense record not found")
    if (expense.source_type or "manual") != "manual":
        raise HTTPException(
            status_code=400,
            detail=f"Auto-synced expense ({expense.source_type}) must be edited from its source record.",
        )

    values = data.model_dump(exclude_unset=True)
    if values.get("vehicle_id") is not None:
        if not db.query(Vehicle).filter(Vehicle.id == values["vehicle_id"]).first():
            raise HTTPException(status_code=404, detail="Vehicle not found")
    if values.get("trip_id") is not None:
        if not db.query(Trip).filter(Trip.id == values["trip_id"]).first():
            raise HTTPException(status_code=404, detail="Trip not found")

    for key, value in values.items():
        setattr(expense, key, value)

    db.commit()
    db.refresh(expense)
    return expense


@router.delete("/{expense_id}")
def delete_expense(
    expense_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    expense = db.query(Expense).filter(Expense.id == expense_id).first()
    if not expense:
        raise HTTPException(status_code=404, detail="Expense record not found")

    db.delete(expense)
    db.commit()
    return {"message": "Expense deleted successfully."}
