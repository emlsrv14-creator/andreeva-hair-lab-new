from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.auth import require_telegram_user
from app.database import get_connection
from app.notifications import notify_admins_new_appointment

router = APIRouter(prefix="/api/booking", tags=["booking"])


class AppointmentCreate(BaseModel):
    slot_id: int = Field(gt=0)
    service_ids: list[int] = Field(min_length=1, max_length=20)
    note: str = Field(default="", max_length=1000)


@router.get("/dates")
async def available_dates(month: str = Query(pattern=r"^\\d{4}-\\d{2}$"), service_ids: list[int] = Query(default=[])):
    try:
        year, month_number = map(int, month.split("-"))
        first_day = date(year, month_number, 1)
        next_month = date(year + (month_number == 12), month_number % 12 + 1, 1)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid month")

    async with await get_connection() as conn:
        async with conn.cursor() as cur:
            duration = 0
            if service_ids:
                await cur.execute(
                    "SELECT COALESCE(SUM(duration_minutes), 0) AS total, COUNT(*) AS count FROM services WHERE id = ANY(%s) AND is_active = TRUE",
                    (service_ids,),
                )
                service_info = await cur.fetchone()
                if service_info["count"] != len(set(service_ids)):
                    raise HTTPException(status_code=422, detail="One or more selected services are unavailable")
                duration = service_info["total"]
            await cur.execute(
                """
                SELECT DISTINCT (s.starts_at AT TIME ZONE 'Europe/Moscow')::date AS booking_date
                FROM booking_slots s
                WHERE s.is_available = TRUE
                  AND s.starts_at >= (%s::date::timestamp AT TIME ZONE 'Europe/Moscow')
                  AND s.starts_at < (%s::date::timestamp AT TIME ZONE 'Europe/Moscow')
                  AND s.starts_at > now()
                  AND (%s = 0 OR s.ends_at >= s.starts_at + (%s * interval '1 minute'))
                  AND NOT EXISTS (
                    SELECT 1 FROM appointments a
                    WHERE a.starts_at < CASE WHEN %s > 0 THEN s.starts_at + (%s * interval '1 minute') ELSE s.ends_at END
                      AND a.ends_at > s.starts_at
                      AND a.status IN ('pending','confirmed')
                  )
                ORDER BY booking_date
                """,
                (first_day, next_month, duration, duration, duration, duration),
            )
            rows = await cur.fetchall()
    return {"dates": [row["booking_date"].isoformat() for row in rows]}


@router.get("/slots")
async def available_slots(
    day: date = Query(alias="date"),
    service_ids: list[int] = Query(default=[]),
):
    async with await get_connection() as conn:
        async with conn.cursor() as cur:
            duration = 0
            if service_ids:
                await cur.execute(
                    "SELECT COALESCE(SUM(duration_minutes), 0) AS total FROM services WHERE id = ANY(%s) AND is_active = TRUE",
                    (service_ids,),
                )
                result = await cur.fetchone()
                await cur.execute(
                    "SELECT COUNT(*) AS count FROM services WHERE id = ANY(%s) AND is_active = TRUE",
                    (service_ids,),
                )
                count = (await cur.fetchone())["count"]
                if count != len(set(service_ids)):
                    raise HTTPException(status_code=422, detail="One or more selected services are unavailable")
                duration = result["total"]

            await cur.execute(
                """
                SELECT s.id, s.starts_at,
                       CASE WHEN %s > 0 THEN s.starts_at + (%s * interval '1 minute') ELSE s.ends_at END AS appointment_ends_at,
                       s.ends_at AS slot_ends_at
                FROM booking_slots s
                WHERE s.is_available = TRUE
                  AND (s.starts_at AT TIME ZONE 'Europe/Moscow')::date = %s
                  AND s.starts_at > now()
                  AND (%s = 0 OR s.ends_at >= s.starts_at + (%s * interval '1 minute'))
                  AND NOT EXISTS (
                    SELECT 1 FROM appointments a
                    WHERE a.starts_at < CASE WHEN %s > 0
                         THEN s.starts_at + (%s * interval '1 minute') ELSE s.ends_at END
                      AND a.ends_at > s.starts_at
                      AND a.status IN ('pending','confirmed')
                  )
                ORDER BY s.starts_at
                """,
                (duration, duration, day, duration, duration, duration, duration),
            )
            rows = await cur.fetchall()
    return {"slots": [
        {"id": row["id"], "starts_at": row["starts_at"].isoformat(),
         "ends_at": row["appointment_ends_at"].isoformat()}
        for row in rows
    ]}


@router.post("/appointments", status_code=201)
async def create_appointment(payload: AppointmentCreate, auth: dict = Depends(require_telegram_user)):
    if len(set(payload.service_ids)) != len(payload.service_ids):
        raise HTTPException(status_code=422, detail="Duplicate service IDs are not allowed")

    user = auth["user"]
    async with await get_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO clients (telegram_id, telegram_username, first_name, last_name)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (telegram_id) DO UPDATE SET
                      telegram_username = EXCLUDED.telegram_username,
                      first_name = EXCLUDED.first_name,
                      last_name = EXCLUDED.last_name,
                      updated_at = now()
                    RETURNING id
                    """,
                    (auth["telegram_id"], user.get("username"), user.get("first_name", ""), user.get("last_name", "")),
                )
                client = await cur.fetchone()

                await cur.execute(
                    """
                    SELECT id, name, duration_minutes, price_rub
                    FROM services WHERE id = ANY(%s) AND is_active = TRUE
                    ORDER BY id
                    """,
                    (payload.service_ids,),
                )
                services = await cur.fetchall()
                if len(services) != len(payload.service_ids):
                    raise HTTPException(status_code=422, detail="One or more selected services are unavailable")
                total_duration = sum(service["duration_minutes"] for service in services)

                await cur.execute(
                    "SELECT id, starts_at, ends_at, is_available FROM booking_slots WHERE id = %s FOR UPDATE",
                    (payload.slot_id,),
                )
                slot = await cur.fetchone()
                if not slot or not slot["is_available"]:
                    raise HTTPException(status_code=409, detail="This time slot is no longer available")

                appointment_end = slot["starts_at"] + timedelta(minutes=total_duration)
                if appointment_end > slot["ends_at"]:
                    raise HTTPException(status_code=409, detail="Selected services do not fit this time slot")
                if slot["starts_at"] <= datetime.now(timezone.utc):
                    raise HTTPException(status_code=409, detail="This time slot is in the past")

                await cur.execute(
                    """
                    SELECT id FROM appointments
                    WHERE starts_at < %s AND ends_at > %s
                      AND status IN ('pending','confirmed')
                    FOR UPDATE
                    """,
                    (appointment_end, slot["starts_at"]),
                )
                if await cur.fetchone():
                    raise HTTPException(status_code=409, detail="This time overlaps another appointment")

                await cur.execute(
                    """
                    INSERT INTO appointments (client_id, slot_id, starts_at, ends_at, client_note)
                    VALUES (%s, %s, %s, %s, %s)
                    RETURNING id, starts_at, ends_at, status
                    """,
                    (client["id"], slot["id"], slot["starts_at"], appointment_end, payload.note),
                )
                appointment = await cur.fetchone()

                for service in services:
                    await cur.execute(
                        """
                        INSERT INTO appointment_services
                          (appointment_id, service_id, service_name_snapshot,
                           price_snapshot_rub, duration_snapshot_minutes)
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (appointment["id"], service["id"], service["name"],
                         service["price_rub"], service["duration_minutes"]),
                    )

    client_name = " ".join(part for part in [user.get("first_name", ""), user.get("last_name", "")] if part)
    await notify_admins_new_appointment(
        appointment_id=appointment["id"], starts_at=appointment["starts_at"],
        client_name=client_name, username=user.get("username"),
        services=[s["name"] for s in services], note=payload.note,
    )

    return {"appointment": {
        "id": appointment["id"], "starts_at": appointment["starts_at"].isoformat(),
        "ends_at": appointment["ends_at"].isoformat(), "status": appointment["status"],
        "services": [{"id": s["id"], "name": s["name"], "price_rub": s["price_rub"],
                      "duration_minutes": s["duration_minutes"]} for s in services],
        "total_duration_minutes": total_duration,
        "estimated_total_rub": sum(s["price_rub"] for s in services),
    }}
