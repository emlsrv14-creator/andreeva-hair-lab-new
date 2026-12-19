from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.auth import require_telegram_user
from app.config import settings
from app.database import get_connection
from app.notifications import notify_client_appointment_status, notify_client_appointment_rescheduled

router = APIRouter(prefix="/api/admin", tags=["admin"])


async def require_admin(auth: dict = Depends(require_telegram_user)) -> dict:
    if auth["telegram_id"] not in settings.admin_ids:
        raise HTTPException(status_code=403, detail="Administrator access required")
    return auth


class SlotCreate(BaseModel):
    starts_at: datetime
    ends_at: datetime


class AppointmentStatusUpdate(BaseModel):
    status: Literal["confirmed", "completed", "cancelled", "no_show"]
    admin_note: str = Field(default="", max_length=2000)


@router.post("/calendar/slots", status_code=201)
async def create_slot(payload: SlotCreate, admin: dict = Depends(require_admin)):
    if payload.starts_at.tzinfo is None or payload.ends_at.tzinfo is None:
        raise HTTPException(status_code=422, detail="Date/time must include timezone")
    if payload.ends_at <= payload.starts_at:
        raise HTTPException(status_code=422, detail="Slot end must be after start")
    if payload.starts_at <= datetime.now(payload.starts_at.tzinfo):
        raise HTTPException(status_code=422, detail="Cannot create a slot in the past")

    async with get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO booking_slots (starts_at, ends_at)
                VALUES (%s, %s)
                ON CONFLICT (starts_at, ends_at) DO NOTHING
                RETURNING id, starts_at, ends_at, is_available
                """,
                (payload.starts_at, payload.ends_at),
            )
            row = await cur.fetchone()
            if not row:
                raise HTTPException(status_code=409, detail="This slot already exists")
            await cur.execute(
                """
                INSERT INTO admin_audit_log (admin_telegram_id, action, entity_type, entity_id, details)
                VALUES (%s, 'create', 'booking_slot', %s, jsonb_build_object('starts_at', %s, 'ends_at', %s))
                """,
                (admin["telegram_id"], row["id"], payload.starts_at.isoformat(), payload.ends_at.isoformat()),
            )
    return {"slot": {
        "id": row["id"], "starts_at": row["starts_at"].isoformat(),
        "ends_at": row["ends_at"].isoformat(), "is_available": row["is_available"]
    }}


@router.get("/calendar/slots")
async def list_slots(
    date_from: datetime = Query(),
    date_to: datetime = Query(),
    admin: dict = Depends(require_admin),
):
    if date_from.tzinfo is None or date_to.tzinfo is None or date_to <= date_from:
        raise HTTPException(status_code=422, detail="Provide a valid timezone-aware date range")
    async with get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT s.id, s.starts_at, s.ends_at, s.is_available,
                       a.id AS appointment_id, a.status AS appointment_status,
                       a.starts_at AS appointment_starts_at, a.ends_at AS appointment_ends_at,
                       c.telegram_id, c.telegram_username, c.first_name, c.last_name,
                       (SELECT p.actual_amount_rub FROM payments p WHERE p.appointment_id=a.id) AS actual_paid_rub,
                       (SELECT string_agg(aps.service_name_snapshot, ', ' ORDER BY aps.service_name_snapshot)
                        FROM appointment_services aps WHERE aps.appointment_id=a.id) AS service_names
                FROM booking_slots s
                LEFT JOIN LATERAL (
                    SELECT a0.id, a0.client_id, a0.status, a0.starts_at, a0.ends_at
                    FROM appointments a0
                    WHERE a0.slot_id = s.id
                    ORDER BY a0.created_at DESC
                    LIMIT 1
                ) a ON TRUE
                LEFT JOIN clients c ON c.id = a.client_id
                WHERE s.starts_at >= %s AND s.starts_at < %s
                ORDER BY s.starts_at
                """,
                (date_from, date_to),
            )
            rows = await cur.fetchall()
    return {"slots": [{
        "id": r["id"], "starts_at": r["starts_at"].isoformat(),
        "ends_at": r["ends_at"].isoformat(), "is_available": r["is_available"],
        "appointment": None if r["appointment_id"] is None else {
            "id": r["appointment_id"], "status": r["appointment_status"],
            "starts_at": r["appointment_starts_at"].isoformat(), "ends_at": r["appointment_ends_at"].isoformat(),
            "telegram_id": r["telegram_id"], "username": r["telegram_username"],
            "first_name": r["first_name"], "last_name": r["last_name"],
            "actual_paid_rub": r["actual_paid_rub"], "service_names": r["service_names"] or ""
        }
    } for r in rows]}


@router.delete("/calendar/slots/{slot_id}")
async def delete_slot(slot_id: int, admin: dict = Depends(require_admin)):
    async with get_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("SELECT id FROM booking_slots WHERE id = %s FOR UPDATE", (slot_id,))
                if not await cur.fetchone():
                    raise HTTPException(status_code=404, detail="Slot not found")
                await cur.execute(
                    "SELECT id FROM appointments WHERE slot_id = %s AND status IN ('pending','confirmed')",
                    (slot_id,),
                )
                if await cur.fetchone():
                    raise HTTPException(status_code=409, detail="Cannot delete a booked slot")
                await cur.execute("DELETE FROM booking_slots WHERE id = %s", (slot_id,))
                await cur.execute(
                    """
                    INSERT INTO admin_audit_log (admin_telegram_id, action, entity_type, entity_id)
                    VALUES (%s, 'delete', 'booking_slot', %s)
                    """,
                    (admin["telegram_id"], slot_id),
                )
    return {"ok": True}


@router.get("/appointments")
async def list_appointments(
    date_from: datetime = Query(),
    date_to: datetime = Query(),
    status: str | None = Query(default=None),
    admin: dict = Depends(require_admin),
):
    allowed = {"pending", "confirmed", "completed", "cancelled", "no_show"}
    if date_from.tzinfo is None or date_to.tzinfo is None or date_to <= date_from:
        raise HTTPException(status_code=422, detail="Provide a valid timezone-aware date range")
    if status is not None and status not in allowed:
        raise HTTPException(status_code=422, detail="Invalid appointment status")
    async with get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT a.id, a.starts_at, a.ends_at, a.status, a.client_note, a.admin_note,
                       c.telegram_id, c.telegram_username, c.first_name, c.last_name,
                       COALESCE(SUM(p.actual_amount_rub), 0) AS actual_paid_rub
                FROM appointments a
                JOIN clients c ON c.id = a.client_id
                LEFT JOIN payments p ON p.appointment_id = a.id
                WHERE a.starts_at >= %s AND a.starts_at < %s
                  AND (%s IS NULL OR a.status = %s)
                GROUP BY a.id, c.id
                ORDER BY a.starts_at
                """,
                (date_from, date_to, status, status),
            )
            rows = await cur.fetchall()
    return {"appointments": [{
        "id": r["id"], "starts_at": r["starts_at"].isoformat(),
        "ends_at": r["ends_at"].isoformat(), "status": r["status"],
        "client_note": r["client_note"], "admin_note": r["admin_note"],
        "client": {"telegram_id": r["telegram_id"], "username": r["telegram_username"],
                   "first_name": r["first_name"], "last_name": r["last_name"]},
        "actual_paid_rub": r["actual_paid_rub"]
    } for r in rows]}


@router.patch("/appointments/{appointment_id}/status")
async def update_appointment_status(
    appointment_id: int,
    payload: AppointmentStatusUpdate,
    admin: dict = Depends(require_admin),
):
    async with get_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT a.id, a.status, a.starts_at, c.telegram_id FROM appointments a JOIN clients c ON c.id=a.client_id WHERE a.id = %s FOR UPDATE OF a",
                    (appointment_id,),
                )
                appointment = await cur.fetchone()
                if not appointment:
                    raise HTTPException(status_code=404, detail="Appointment not found")
                if appointment["status"] in {"cancelled", "no_show"} and payload.status in {"confirmed", "completed"}:
                    raise HTTPException(status_code=409, detail="Cannot reactivate a cancelled or missed appointment")
                await cur.execute(
                    """
                    UPDATE appointments SET status = %s, admin_note = %s, updated_at = now()
                    WHERE id = %s RETURNING id, status
                    """,
                    (payload.status, payload.admin_note, appointment_id),
                )
                updated = await cur.fetchone()
                await cur.execute(
                    """
                    INSERT INTO admin_audit_log (admin_telegram_id, action, entity_type, entity_id, details)
                    VALUES (%s, 'update_status', 'appointment', %s, jsonb_build_object('status', %s))
                    """,
                    (admin["telegram_id"], appointment_id, payload.status),
                )
    await notify_client_appointment_status(
        telegram_id=appointment["telegram_id"], appointment_id=updated["id"],
        starts_at=appointment["starts_at"], status=updated["status"], admin_note=payload.admin_note,
    )
    return {"appointment": {"id": updated["id"], "status": updated["status"]}}


class AppointmentReschedule(BaseModel):
    new_slot_id: int = Field(gt=0)


@router.patch("/appointments/{appointment_id}/reschedule")
async def reschedule_appointment(appointment_id: int, payload: AppointmentReschedule, admin: dict = Depends(require_admin)):
    async with get_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("SELECT a.id, a.status, a.starts_at, a.ends_at, c.telegram_id FROM appointments a JOIN clients c ON c.id=a.client_id WHERE a.id=%s FOR UPDATE OF a", (appointment_id,))
                appointment = await cur.fetchone()
                if not appointment:
                    raise HTTPException(status_code=404, detail="Appointment not found")
                if appointment["status"] not in {"pending", "confirmed"}:
                    raise HTTPException(status_code=409, detail="Only active appointments can be rescheduled")
                await cur.execute("SELECT id, starts_at, ends_at, is_available FROM booking_slots WHERE id=%s FOR UPDATE", (payload.new_slot_id,))
                slot = await cur.fetchone()
                if not slot or not slot["is_available"]:
                    raise HTTPException(status_code=409, detail="Selected slot is unavailable")
                duration = appointment["ends_at"] - appointment["starts_at"]
                new_end = slot["starts_at"] + duration
                if slot["starts_at"] <= datetime.now(slot["starts_at"].tzinfo) or new_end > slot["ends_at"]:
                    raise HTTPException(status_code=409, detail="Selected slot cannot fit appointment")
                await cur.execute("SELECT id FROM appointments WHERE id<>%s AND starts_at<%s AND ends_at>%s AND status IN ('pending','confirmed') FOR UPDATE", (appointment_id, new_end, slot["starts_at"]))
                if await cur.fetchone():
                    raise HTTPException(status_code=409, detail="Selected time overlaps another appointment")
                await cur.execute("UPDATE appointments SET slot_id=%s, starts_at=%s, ends_at=%s, updated_at=now() WHERE id=%s RETURNING id, starts_at, ends_at", (slot["id"], slot["starts_at"], new_end, appointment_id))
                updated = await cur.fetchone()
                await cur.execute("INSERT INTO admin_audit_log (admin_telegram_id, action, entity_type, entity_id) VALUES (%s, 'reschedule', 'appointment', %s)", (admin["telegram_id"], appointment_id))
    await notify_client_appointment_rescheduled(telegram_id=appointment["telegram_id"], appointment_id=appointment_id, old_starts_at=appointment["starts_at"], new_starts_at=updated["starts_at"])
    return {"appointment": {"id": updated["id"], "starts_at": updated["starts_at"].isoformat(), "ends_at": updated["ends_at"].isoformat()}}


@router.get("/appointments/{appointment_id}/reschedule-slots")
async def reschedule_slots(appointment_id: int, day: date = Query(alias="date"), admin: dict = Depends(require_admin)):
    async with get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT starts_at, ends_at, status FROM appointments WHERE id=%s", (appointment_id,))
            appointment = await cur.fetchone()
            if not appointment:
                raise HTTPException(status_code=404, detail="Appointment not found")
            if appointment["status"] not in {"pending", "confirmed"}:
                raise HTTPException(status_code=409, detail="Only active appointments can be rescheduled")
            duration = appointment["ends_at"] - appointment["starts_at"]
            await cur.execute("SELECT s.id, s.starts_at FROM booking_slots s WHERE s.is_available=TRUE AND s.starts_at::date=%s AND s.starts_at>now() AND s.ends_at>=s.starts_at+%s AND NOT EXISTS (SELECT 1 FROM appointments a WHERE a.id<>%s AND a.starts_at<s.starts_at+%s AND a.ends_at>s.starts_at AND a.status IN ('pending','confirmed')) ORDER BY s.starts_at", (day,duration,appointment_id,duration))
            rows = await cur.fetchall()
    return {"slots": [{"id": row["id"], "starts_at": row["starts_at"].isoformat()} for row in rows]}

class AppointmentDurationUpdate(BaseModel):
    duration_minutes: int = Field(ge=15, le=1440)


@router.patch("/appointments/{appointment_id}/duration")
async def update_appointment_duration(
    appointment_id: int,
    payload: AppointmentDurationUpdate,
    admin: dict = Depends(require_admin),
):
    """Adjust the duration of one appointment without changing its start time."""
    async with get_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT a.id, a.starts_at, a.ends_at, a.status, a.slot_id,
                           s.ends_at AS slot_ends_at
                    FROM appointments a
                    LEFT JOIN booking_slots s ON s.id = a.slot_id
                    WHERE a.id = %s
                    FOR UPDATE OF a
                    """,
                    (appointment_id,),
                )
                appointment = await cur.fetchone()
                if not appointment:
                    raise HTTPException(status_code=404, detail="Appointment not found")
                if appointment["status"] not in {"pending", "confirmed"}:
                    raise HTTPException(status_code=409, detail="Only active appointments can be adjusted")
                new_end = appointment["starts_at"] + timedelta(minutes=payload.duration_minutes)
                if appointment["slot_ends_at"] and new_end > appointment["slot_ends_at"]:
                    raise HTTPException(status_code=409, detail="The adjusted duration exceeds the available calendar window")
                await cur.execute(
                    """
                    SELECT id FROM appointments
                    WHERE id <> %s AND starts_at < %s AND ends_at > %s
                      AND status IN ('pending', 'confirmed')
                    FOR UPDATE
                    """,
                    (appointment_id, new_end, appointment["starts_at"]),
                )
                if await cur.fetchone():
                    raise HTTPException(status_code=409, detail="The adjusted duration overlaps another appointment")
                await cur.execute(
                    """
                    UPDATE appointments SET ends_at = %s, updated_at = now()
                    WHERE id = %s RETURNING id, starts_at, ends_at
                    """,
                    (new_end, appointment_id),
                )
                updated = await cur.fetchone()
                await cur.execute(
                    """
                    INSERT INTO admin_audit_log (admin_telegram_id, action, entity_type, entity_id, details)
                    VALUES (%s, 'adjust_duration', 'appointment', %s,
                            jsonb_build_object('duration_minutes', %s))
                    """,
                    (admin["telegram_id"], appointment_id, payload.duration_minutes),
                )
    return {"appointment": {
        "id": updated["id"],
        "starts_at": updated["starts_at"].isoformat(),
        "ends_at": updated["ends_at"].isoformat(),
        "duration_minutes": payload.duration_minutes,
    }}
