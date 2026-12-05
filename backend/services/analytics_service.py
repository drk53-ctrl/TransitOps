from datetime import date, timedelta
from sqlalchemy.orm import Session, joinedload

from backend.model import Driver, Expense, Fuel, Maintenance, Trip, Vehicle
from backend.services.expense_service import get_expense_breakdown
from backend.services.maintenance_service import get_maintenance_alerts
from backend.services.trip_service import ACTIVE_TRIP_STATUSES


def get_dashboard_data(db: Session) -> dict:
    today = date.today()
    soon_limit = today + timedelta(days=30)

    vehicles = db.query(Vehicle).all()
    drivers = db.query(Driver).all()
    trips = (
        db.query(Trip)
        .options(joinedload(Trip.vehicle), joinedload(Trip.driver))
        .order_by(Trip.id.desc())
        .all()
    )

    total_vehicles = len(vehicles)
    available_vehicles = sum(1 for v in vehicles if v.status == "Available")
    on_trip_vehicles = sum(1 for v in vehicles if v.status == "On Trip")
    maintenance_vehicles = sum(1 for v in vehicles if v.status == "Maintenance")
    active_fleet = sum(1 for v in vehicles if v.status != "Inactive")
    utilization_rate = round((on_trip_vehicles / active_fleet) * 100, 1) if active_fleet > 0 else 0.0

    total_drivers = len(drivers)
    available_drivers = sum(
        1
        for d in drivers
        if d.status == "Available" and d.license_expiry and d.license_expiry >= today
    )
    expired_licenses = [d for d in drivers if not d.license_expiry or d.license_expiry < today]
    expiring_licenses = [
        d
        for d in drivers
        if d.license_expiry and today <= d.license_expiry <= soon_limit
    ]

    active_trips = [t for t in trips if t.status in ACTIVE_TRIP_STATUSES]
    scheduled_trips = [t for t in trips if t.status in ("Scheduled", "Draft")]
    completed_trips = [t for t in trips if t.status == "Completed"]

    alerts = get_maintenance_alerts(db, days=30)
    expense_summary = get_expense_breakdown(db)
    total_revenue = round(sum(float(t.revenue or 0.0) for t in trips if t.status != "Cancelled"), 2)

    return {
        "summary": {
            "total_vehicles": total_vehicles,
            "available_vehicles": available_vehicles,
            "on_trip_vehicles": on_trip_vehicles,
            "maintenance_vehicles": maintenance_vehicles,
            "utilization_rate": utilization_rate,
            "total_drivers": total_drivers,
            "available_drivers": available_drivers,
            "expired_licenses_count": len(expired_licenses),
            "expiring_licenses_count": len(expiring_licenses),
            "active_trips": len(active_trips),
            "scheduled_trips": len(scheduled_trips),
            "completed_trips": len(completed_trips),
            "pending_maintenance": len(alerts["pending"]),
            "overdue_maintenance": len(alerts["overdue"]),
            "total_expenses": expense_summary["total_expense"],
            "fuel_expense": expense_summary["fuel_expense"],
            "maintenance_expense": expense_summary["maintenance_expense"],
            "toll_expense": expense_summary["toll_expense"],
            "total_revenue": total_revenue,
        },
        "recent_trips": trips[:6],
        "active_trip_list": active_trips[:6],
        "upcoming_maintenance": (alerts["overdue"] + alerts["upcoming"] + alerts["pending"])[:6],
        "expired_license_drivers": expired_licenses[:5],
        "expiring_license_drivers": expiring_licenses[:5],
        "expense_breakdown": expense_summary,
    }


def get_reports_analytics(db: Session) -> dict:
    vehicles = db.query(Vehicle).all()
    trips = db.query(Trip).all()
    fuels = db.query(Fuel).all()
    expenses = db.query(Expense).all()

    completed_trips = [t for t in trips if t.status == "Completed"]
    active_trips = [t for t in trips if t.status in ACTIVE_TRIP_STATUSES]
    non_cancelled_trips = [t for t in trips if t.status != "Cancelled"]

    total_distance = round(
        sum(float(t.actual_distance if t.actual_distance is not None else (t.distance or 0.0)) for t in completed_trips),
        2,
    )
    total_fuel_litres = round(sum(float(f.quantity or 0.0) for f in fuels), 2)
    expense_summary = get_expense_breakdown(db)

    total_revenue = round(sum(float(t.revenue or 0.0) for t in non_cancelled_trips), 2)
    total_acquisition_cost = round(sum(float(v.acquisition_cost or 0.0) for v in vehicles), 2)
    net_profit = round(total_revenue - expense_summary["total_expense"], 2)
    fleet_roi = (
        round((net_profit / total_acquisition_cost) * 100, 2)
        if total_acquisition_cost > 0
        else 0.0
    )
    cost_per_km = round(expense_summary["total_expense"] / total_distance, 2) if total_distance > 0 else 0.0
    fuel_efficiency = round(total_distance / total_fuel_litres, 2) if total_fuel_litres > 0 else 0.0

    # Per-vehicle breakdown
    vehicle_metrics = []
    for v in vehicles:
        v_trips = [t for t in non_cancelled_trips if t.vehicle_id == v.id]
        v_completed = [t for t in v_trips if t.status == "Completed"]
        v_dist = round(
            sum(float(t.actual_distance if t.actual_distance is not None else (t.distance or 0.0)) for t in v_completed),
            2,
        )
        v_rev = round(sum(float(t.revenue or 0.0) for t in v_trips), 2)
        v_exp = round(sum(float(e.amount or 0.0) for e in expenses if e.vehicle_id == v.id), 2)
        v_fuel = round(sum(float(f.quantity or 0.0) for f in fuels if f.vehicle_id == v.id), 2)
        v_net = round(v_rev - v_exp, 2)
        acq = float(v.acquisition_cost or 0.0)
        v_roi = round((v_net / acq) * 100, 2) if acq > 0 else 0.0

        vehicle_metrics.append(
            {
                "id": v.id,
                "vehicle_number": v.vehicle_number,
                "vehicle_type": v.vehicle_type,
                "status": v.status,
                "trip_count": len(v_trips),
                "completed_trips": len(v_completed),
                "total_distance": v_dist,
                "fuel_litres": v_fuel,
                "total_expense": v_exp,
                "revenue": v_rev,
                "net_profit": v_net,
                "acquisition_cost": acq,
                "roi_percent": v_roi,
            }
        )

    active_fleet = sum(1 for v in vehicles if v.status != "Inactive")
    on_trip_count = sum(1 for v in vehicles if v.status == "On Trip")
    utilization_percent = round((on_trip_count / active_fleet) * 100, 1) if active_fleet > 0 else 0.0

    return {
        "total_trips": len(non_cancelled_trips),
        "completed_trips": len(completed_trips),
        "active_trips": len(active_trips),
        "total_distance": total_distance,
        "total_fuel_litres": total_fuel_litres,
        "fuel_efficiency": fuel_efficiency,
        "fuel_expense": expense_summary["fuel_expense"],
        "maintenance_expense": expense_summary["maintenance_expense"],
        "toll_expense": expense_summary["toll_expense"],
        "other_expense": expense_summary["other_expense"],
        "total_expense": expense_summary["total_expense"],
        "total_revenue": total_revenue,
        "net_profit": net_profit,
        "total_acquisition_cost": total_acquisition_cost,
        "fleet_roi": fleet_roi,
        "cost_per_km": cost_per_km,
        "utilization_percent": utilization_percent,
        "vehicle_metrics": vehicle_metrics,
    }
