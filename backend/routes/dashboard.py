from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.auth import get_current_user
from backend.database import get_db
from backend.model import User
from backend.services.analytics_service import get_dashboard_data

router = APIRouter(
    prefix="/api/dashboard",
    tags=["Dashboard"],
)


@router.get("")
def dashboard(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    data = get_dashboard_data(db)
    return {
        "summary": data["summary"],
        "expense_breakdown": data["expense_breakdown"],
        "recent_trips": [
            {
                "id": trip.id,
                "vehicle_id": trip.vehicle_id,
                "vehicle_number": trip.vehicle.vehicle_number if trip.vehicle else None,
                "driver_id": trip.driver_id,
                "driver_name": trip.driver.name if trip.driver else None,
                "source": trip.source,
                "destination": trip.destination,
                "status": trip.status,
                "start_time": trip.start_time,
            }
            for trip in data["recent_trips"]
        ],
        "upcoming_maintenance": [
            {
                "id": item.id,
                "vehicle_id": item.vehicle_id,
                "vehicle_number": item.vehicle.vehicle_number if item.vehicle else None,
                "service_type": item.service_type,
                "description": item.description,
                "next_service_date": item.next_service_date,
                "status": item.status,
            }
            for item in data["upcoming_maintenance"]
        ],
        "expired_license_drivers": [
            {"id": d.id, "name": d.name, "license_expiry": d.license_expiry}
            for d in data["expired_license_drivers"]
        ],
        "expiring_license_drivers": [
            {"id": d.id, "name": d.name, "license_expiry": d.license_expiry}
            for d in data["expiring_license_drivers"]
        ],
    }
