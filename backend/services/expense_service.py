from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from backend.model import Expense


def sync_source_expense(
    db: Session,
    source_type: str,
    source_id: int,
    category: str,
    amount: Optional[float],
    expense_date: Optional[date],
    description: str,
    vehicle_id: Optional[int] = None,
    trip_id: Optional[int] = None,
) -> Optional[Expense]:
    """Create, update, or remove an auto-calculated operational expense linked to a source record."""
    existing = (
        db.query(Expense)
        .filter(Expense.source_type == source_type, Expense.source_id == source_id)
        .first()
    )

    clean_amount = float(amount or 0.0)
    if clean_amount <= 0:
        if existing:
            db.delete(existing)
        return None

    target_date = expense_date or date.today()
    if existing:
        existing.category = category
        existing.amount = clean_amount
        existing.date = target_date
        existing.description = description
        existing.vehicle_id = vehicle_id
        existing.trip_id = trip_id
        return existing

    expense = Expense(
        vehicle_id=vehicle_id,
        trip_id=trip_id,
        category=category,
        description=description,
        amount=clean_amount,
        date=target_date,
        source_type=source_type,
        source_id=source_id,
    )
    db.add(expense)
    return expense


def delete_source_expense(db: Session, source_type: str, source_id: int) -> None:
    existing = (
        db.query(Expense)
        .filter(Expense.source_type == source_type, Expense.source_id == source_id)
        .first()
    )
    if existing:
        db.delete(existing)


def get_expense_breakdown(db: Session) -> dict:
    expenses = db.query(Expense).all()
    fuel_expense = 0.0
    maintenance_expense = 0.0
    toll_expense = 0.0
    other_expense = 0.0

    for item in expenses:
        cat = (item.category or "").strip().lower()
        amt = float(item.amount or 0.0)
        if cat == "fuel":
            fuel_expense += amt
        elif cat in ("maintenance", "repair", "repairs"):
            maintenance_expense += amt
        elif cat in ("toll", "tolls"):
            toll_expense += amt
        else:
            other_expense += amt

    total_expense = fuel_expense + maintenance_expense + toll_expense + other_expense
    return {
        "fuel_expense": round(fuel_expense, 2),
        "maintenance_expense": round(maintenance_expense, 2),
        "toll_expense": round(toll_expense, 2),
        "other_expense": round(other_expense, 2),
        "total_expense": round(total_expense, 2),
    }
