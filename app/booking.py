from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.auth import require_telegram_user
from app.database import get_connection

router = APIRouter(prefix="/api/booking", tags=["booking"])


class AppointmentCreate(BaseModel):
    slot_id: int = Field(gt=0)
    note: str = Field(default="", max_length=1000)


@router.get("/dates")
async def available_dates(month: str = Query(pattern=r"^\d{4}-\d{2}$")):
    try:
        year, month_number = map(int, month.split("-"))
        first_day = date(year, month_number, 1)
        if month_number == 12:
            next_month = date(year + 1, 1, 1)
        else:
            next_month = date(year, month_number + 1, 1)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid month")

    async with await _connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT DISTINCT starts_at::date AS booking_date
                FROM booking_slots s
                WHERE s.is_available = TRUE
                  AND s.starts_at >= %s AND s.starts_at < %s
                  AND NOT EXISTS (
                    SELECT 1 FROM appointments a
                    WHERE a.slot_id = s.id AND a.status IN ('pending','confirmed')
                  )
                ORDER BY booking_date
                """,
                (first_day, next_month),
            )
            rows = await cur.fetchall()
    return {"dates": [row["booking_date"].isoformat() for row in rows]}


@router.get("/slots")
async def available_slots(day: date = Query(alias="date")):
    async with await _connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT s.id, s.starts_at, s.ends_at
                FROM booking_slots s
                WHERE s.is_available = TRUE
                  AND s.starts_at::date = %s
                  AND s.starts_at > now()
                  AND NOT EXISTS (
                    SELECT 1 FROM appointments a
                    WHERE a.slot_id = s.id AND a.status IN ('pending','confirmed')
                  )
                ORDER BY s.starts_at
                """,
                (day,),
            )
            rows = await cur.fetchall()
    return {"slots": [
        {"id": row["id"], "starts_at": row["starts_at"].isoformat(), "ends_at": row["ends_at"].isoformat()}
        for row in rows
    ]}


@router.post("/appointments", status_code=201)
async def create_appointment(payload: AppointmentCreate, auth: dict = Depends(require_telegram_user)):
    user = auth["user"]
    async with await _connection() as conn:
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
                    "SELECT id, starts_at, ends_at, is_available FROM booking_slots WHERE id = %s FOR UPDATE",
                    (payload.slot_id,),
                )
                slot = await cur.fetchone()
                if not slot or not slot["is_available"]:
                    raise HTTPException(status_code=409, detail="This time slot is no longer available")

                await cur.execute(
                    "SELECT 1 FROM appointments WHERE slot_id = %s AND status IN ('pending','confirmed')",
                    (payload.slot_id,),
                )
                if await cur.fetchone():
                    raise HTTPException(status_code=409, detail="This time slot has already been booked")

                await cur.execute(
                    """
                    INSERT INTO appointments (client_id, slot_id, starts_at, ends_at, client_note)
                    VALUES (%s, %s, %s, %s, %s)
                    RETURNING id, starts_at, ends_at, status
                    """,
                    (client["id"], slot["id"], slot["starts_at"], slot["ends_at"], payload.note),
                )
                appointment = await cur.fetchone()
    return {
        "appointment": {
            "id": appointment["id"],
            "starts_at": appointment["starts_at"].isoformat(),
            "ends_at": appointment["ends_at"].isoformat(),
            "status": appointment["status"],
        }
    }


async def _connection():
    return get_connection()
