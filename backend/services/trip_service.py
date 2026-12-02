from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from backend.model import Driver, Fuel, Maintenance, Trip, Vehicle
from backend.services.expense_service import delete_source_expense, sync_source_expense

ACTIVE_TRIP_STATUSES = ("Running", "Dispatched")
BOOKED_TRIP_STATUSES = ("Scheduled", "Draft", "Running", "Dispatched")


def _trip_window(trip: Trip) -> tuple[datetime, datetime]:
    start = trip.scheduled_start or trip.start_time or trip.created_at or datetime.now()
    end = trip.scheduled_end or trip.end_time or (start + timedelta(hours=4))
    if end <= start:
        end = start + timedelta(hours=1)
    return start, end


def _windows_overlap(s1: datetime, e1: datetime, s2: datetime, e2: datetime) -> bool:
    return s1 < e2 and s2 < e1


def _has_pending_maintenance(db: Session, vehicle_id: int) -> bool:
    return (
        db.query(Maintenance)
        .filter(
            Maintenance.vehicle_id == vehicle_id,
            Maintenance.status.in_(["Pending", "In Progress"]),
        )
        .first()
        is not None
    )


def validate_trip_assignment(
    db: Session,
    vehicle_id: int,
    driver_id: int,
    cargo_weight: float = 0.0,
    scheduled_start: Optional[datetime] = None,
    scheduled_end: Optional[datetime] = None,
    exclude_trip_id: Optional[int] = None,
    is_dispatch: bool = True,
) -> tuple[Optional[Vehicle], Optional[Driver], Optional[str]]:
    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
    if not vehicle:
        return None, None, "Vehicle not found."

    driver = db.query(Driver).filter(Driver.id == driver_id).first()
    if not driver:
        return None, None, "Driver not found."

    # 1. Vehicles under maintenance or inactive cannot be dispatched/assigned
    if vehicle.status in ("Maintenance", "Inactive") or _has_pending_maintenance(db, vehicle_id):
        return (
            None,
            None,
            f"Vehicle {vehicle.vehicle_number} is under maintenance or inactive and cannot be dispatched.",
        )

    # 2. Drivers with expired licenses or inactive status cannot be assigned
    if driver.status == "Inactive":
        return None, None, f"Driver {driver.name} is inactive and cannot be assigned."
    if not driver.license_expiry:
        return None, None, f"Driver {driver.name} has no license expiry date recorded."
    if driver.license_expiry < date.today():
        return (
            None,
            None,
            f"Driver {driver.name}'s license expired on {driver.license_expiry} and cannot be assigned.",
        )

    # 3. Cargo weight must not exceed vehicle capacity
    weight = float(cargo_weight or 0.0)
    if weight < 0:
        return None, None, "Cargo weight cannot be negative."
    if vehicle.capacity is not None and weight > float(vehicle.capacity):
        return (
            None,
            None,
            f"Cargo weight ({weight}) exceeds vehicle {vehicle.vehicle_number} capacity ({vehicle.capacity}).",
        )

    # 4. Prevent double-booking of vehicles and drivers
    if is_dispatch:
        if vehicle.status == "On Trip":
            return None, None, f"Vehicle {vehicle.vehicle_number} is already on an active trip."
        if driver.status == "On Trip":
            return None, None, f"Driver {driver.name} is already on an active trip."

    req_start = scheduled_start or datetime.now()
    req_end = scheduled_end or (req_start + timedelta(hours=4))
    if req_end <= req_start:
        return None, None, "Scheduled end time must be after start time."

    existing_vehicle_trips = db.query(Trip).filter(
        Trip.vehicle_id == vehicle_id,
        Trip.status.in_(BOOKED_TRIP_STATUSES),
    )
    if exclude_trip_id is not None:
        existing_vehicle_trips = existing_vehicle_trips.filter(Trip.id != exclude_trip_id)

    for existing in existing_vehicle_trips.all():
        if is_dispatch and existing.status in ACTIVE_TRIP_STATUSES:
            return (
                None,
                None,
                f"Vehicle {vehicle.vehicle_number} is already assigned to active trip #{existing.id}.",
            )
        ex_start, ex_end = _trip_window(existing)
        if _windows_overlap(req_start, req_end, ex_start, ex_end):
            return (
                None,
                None,
                f"Vehicle {vehicle.vehicle_number} is double-booked with trip #{existing.id}.",
            )

    existing_driver_trips = db.query(Trip).filter(
        Trip.driver_id == driver_id,
        Trip.status.in_(BOOKED_TRIP_STATUSES),
    )
    if exclude_trip_id is not None:
        existing_driver_trips = existing_driver_trips.filter(Trip.id != exclude_trip_id)

    for existing in existing_driver_trips.all():
        if is_dispatch and existing.status in ACTIVE_TRIP_STATUSES:
            return (
                None,
                None,
                f"Driver {driver.name} is already assigned to active trip #{existing.id}.",
            )
        ex_start, ex_end = _trip_window(existing)
        if _windows_overlap(req_start, req_end, ex_start, ex_end):
            return (
                None,
                None,
                f"Driver {driver.name} is double-booked with trip #{existing.id}.",
            )

    return vehicle, driver, None


def create_trip_service(db: Session, data) -> tuple[Optional[Trip], Optional[str]]:
    requested_status = (getattr(data, "status", None) or "Running").strip()
    if requested_status not in ("Running", "Scheduled", "Draft"):
        requested_status = "Running"

    is_dispatch = requested_status == "Running"
    scheduled_start = getattr(data, "scheduled_start", None)
    scheduled_end = getattr(data, "scheduled_end", None)
    cargo_weight = float(getattr(data, "cargo_weight", 0.0) or 0.0)

    vehicle, driver, err = validate_trip_assignment(
        db=db,
        vehicle_id=data.vehicle_id,
        driver_id=data.driver_id,
        cargo_weight=cargo_weight,
        scheduled_start=scheduled_start,
        scheduled_end=scheduled_end,
        is_dispatch=is_dispatch,
    )
    if err:
        return None, err

    now = datetime.now()
    trip = Trip(
        vehicle_id=data.vehicle_id,
        driver_id=data.driver_id,
        source=data.source.strip(),
        destination=data.destination.strip(),
        cargo_weight=cargo_weight,
        distance=float(getattr(data, "distance", 0.0) or 0.0),
        scheduled_start=scheduled_start,
        scheduled_end=scheduled_end,
        start_time=now if is_dispatch else None,
        start_odometer=(vehicle.odometer or 0.0) if is_dispatch else None,
        toll_cost=float(getattr(data, "toll_cost", 0.0) or 0.0),
        revenue=float(getattr(data, "revenue", 0.0) or 0.0),
        notes=getattr(data, "notes", None),
        status="Running" if is_dispatch else "Scheduled",
    )

    if is_dispatch:
        vehicle.status = "On Trip"
        driver.status = "On Trip"

    db.add(trip)
    db.flush()

    if trip.toll_cost and trip.toll_cost > 0:
        sync_source_expense(
            db=db,
            source_type="trip_toll",
            source_id=trip.id,
            category="Tolls",
            amount=trip.toll_cost,
            expense_date=date.today(),
            description=f"Trip #{trip.id} tolls ({trip.source} -> {trip.destination})",
            vehicle_id=trip.vehicle_id,
            trip_id=trip.id,
        )

    db.commit()
    db.refresh(trip)
    return trip, None


def dispatch_trip_service(db: Session, trip_id: int) -> tuple[Optional[Trip], Optional[str]]:
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        return None, "Trip not found."

    if trip.status not in ("Scheduled", "Draft"):
        return None, f"Only scheduled or draft trips can be dispatched (current status: {trip.status})."

    vehicle, driver, err = validate_trip_assignment(
        db=db,
        vehicle_id=trip.vehicle_id,
        driver_id=trip.driver_id,
        cargo_weight=trip.cargo_weight or 0.0,
        scheduled_start=datetime.now(),
        scheduled_end=trip.scheduled_end,
        exclude_trip_id=trip.id,
        is_dispatch=True,
    )
    if err:
        return None, err

    trip.status = "Running"
    trip.start_time = datetime.now()
    trip.start_odometer = vehicle.odometer or 0.0
    vehicle.status = "On Trip"
    driver.status = "On Trip"

    db.commit()
    db.refresh(trip)
    return trip, None


def complete_trip_service(
    db: Session,
    trip_id: int,
    end_odometer: Optional[float] = None,
    fuel_used: Optional[float] = None,
    fuel_cost: Optional[float] = None,
    toll_cost: Optional[float] = None,
    revenue: Optional[float] = None,
) -> tuple[Optional[Trip], Optional[str]]:
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        return None, "Trip not found."

    if trip.status not in ACTIVE_TRIP_STATUSES:
        return None, f"Only running trips can be completed (current status: {trip.status})."

    vehicle = db.query(Vehicle).filter(Vehicle.id == trip.vehicle_id).first()
    driver = db.query(Driver).filter(Driver.id == trip.driver_id).first()

    current_odo = float(vehicle.odometer or 0.0) if vehicle else 0.0
    if end_odometer is not None:
        if end_odometer < current_odo:
            return (
                None,
                f"Final odometer ({end_odometer}) cannot be less than current vehicle odometer ({current_odo}).",
            )
        trip.end_odometer = float(end_odometer)
        trip.actual_distance = round(float(end_odometer) - current_odo, 2)
        if vehicle:
            vehicle.odometer = float(end_odometer)
    else:
        planned = float(trip.distance or 0.0)
        trip.actual_distance = planned
        trip.end_odometer = current_odo + planned
        if vehicle:
            vehicle.odometer = current_odo + planned

    if fuel_used is not None:
        trip.fuel_used = float(fuel_used)
        if fuel_used > 0 and fuel_cost is not None and fuel_cost > 0 and vehicle:
            fuel_log = Fuel(
                vehicle_id=vehicle.id,
                trip_id=trip.id,
                quantity=float(fuel_used),
                cost=float(fuel_cost),
                odometer=trip.end_odometer,
                date=date.today(),
                station="Trip Completion Log",
            )
            db.add(fuel_log)
            db.flush()
            sync_source_expense(
                db=db,
                source_type="fuel",
                source_id=fuel_log.id,
                category="Fuel",
                amount=fuel_log.cost,
                expense_date=fuel_log.date,
                description=f"Fuel ({fuel_log.quantity} L) for {vehicle.vehicle_number} on Trip #{trip.id}",
                vehicle_id=vehicle.id,
                trip_id=trip.id,
            )

    if toll_cost is not None:
        trip.toll_cost = float(toll_cost)
        sync_source_expense(
            db=db,
            source_type="trip_toll",
            source_id=trip.id,
            category="Tolls",
            amount=trip.toll_cost,
            expense_date=date.today(),
            description=f"Trip #{trip.id} tolls ({trip.source} -> {trip.destination})",
            vehicle_id=trip.vehicle_id,
            trip_id=trip.id,
        )

    if revenue is not None:
        trip.revenue = float(revenue)

    trip.status = "Completed"
    trip.end_time = datetime.now()

    if vehicle:
        vehicle.status = "Maintenance" if _has_pending_maintenance(db, vehicle.id) else "Available"

    if driver:
        other_active = (
            db.query(Trip)
            .filter(
                Trip.driver_id == driver.id,
                Trip.id != trip.id,
                Trip.status.in_(ACTIVE_TRIP_STATUSES),
            )
            .first()
        )
        if not other_active and driver.status != "Inactive":
            driver.status = "Available"

    db.commit()
    db.refresh(trip)
    return trip, None


def cancel_trip_service(db: Session, trip_id: int) -> tuple[Optional[Trip], Optional[str]]:
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        return None, "Trip not found."

    if trip.status in ("Completed", "Cancelled"):
        return None, f"Trip is already {trip.status}."

    was_active = trip.status in ACTIVE_TRIP_STATUSES
    trip.status = "Cancelled"
    trip.end_time = datetime.now()

    if was_active:
        vehicle = db.query(Vehicle).filter(Vehicle.id == trip.vehicle_id).first()
        driver = db.query(Driver).filter(Driver.id == trip.driver_id).first()

        if vehicle:
            vehicle.status = "Maintenance" if _has_pending_maintenance(db, vehicle.id) else "Available"

        if driver and driver.status != "Inactive":
            other_active = (
                db.query(Trip)
                .filter(
                    Trip.driver_id == driver.id,
                    Trip.id != trip.id,
                    Trip.status.in_(ACTIVE_TRIP_STATUSES),
                )
                .first()
            )
            if not other_active:
                driver.status = "Available"

    delete_source_expense(db, "trip_toll", trip.id)
    db.commit()
    db.refresh(trip)
    return trip, None


def get_active_trips_service(db: Session):
    return (
        db.query(Trip)
        .filter(Trip.status.in_(ACTIVE_TRIP_STATUSES))
        .order_by(Trip.id.desc())
        .all()
    )


def get_completed_trips_service(db: Session):
    return (
        db.query(Trip)
        .filter(Trip.status == "Completed")
        .order_by(Trip.id.desc())
        .all()
    )
