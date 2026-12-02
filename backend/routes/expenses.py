from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.auth import get_current_user, require_roles
from backend.database import get_db
from backend.model import Expense, User, Vehicle
from backend.schemas import ExpenseCreate, ExpenseOut, ExpenseUpdate
from backend.services.expense_service import get_expense_breakdown

router = APIRouter(
    prefix="/api/expenses",
    tags=["Expenses"],
)


@router.get("", response_model=list[ExpenseOut])
def get_expenses(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return db.query(Expense).order_by(Expense.date.desc(), Expense.id.desc()).all()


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

    for key, value in data.model_dump(exclude_unset=True).items():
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
