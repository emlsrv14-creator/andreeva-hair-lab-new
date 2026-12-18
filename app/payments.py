from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import require_telegram_user
from app.bonuses import calculate_earned_coins, coin_expiry_date
from app.config import settings
from app.database import get_connection

router = APIRouter(prefix="/api", tags=["payments-and-coins"])


async def require_admin(auth: dict = Depends(require_telegram_user)) -> dict:
    if auth["telegram_id"] not in settings.admin_ids:
        raise HTTPException(status_code=403, detail="Administrator access required")
    return auth


class PaymentCreate(BaseModel):
    appointment_id: int = Field(gt=0)
    actual_amount_rub: int = Field(ge=0, le=10_000_000)
    note: str = Field(default="", max_length=2000)


class CoinRedeem(BaseModel):
    amount: int = Field(gt=0, le=1_000_000)
    appointment_id: int | None = Field(default=None, gt=0)
    description: str = Field(default="Списание коинов", max_length=500)


@router.post("/admin/payments", status_code=201)
async def record_actual_payment(payload: PaymentCreate, admin: dict = Depends(require_admin)):
    earned = calculate_earned_coins(payload.actual_amount_rub)
    now = datetime.now(timezone.utc)
    expiry = coin_expiry_date(now)

    async with await get_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT a.id, a.client_id, a.status
                    FROM appointments a
                    WHERE a.id = %s
                    FOR UPDATE
                    """,
                    (payload.appointment_id,),
                )
                appointment = await cur.fetchone()
                if not appointment:
                    raise HTTPException(status_code=404, detail="Appointment not found")
                if appointment["status"] != "completed":
                    raise HTTPException(status_code=409, detail="Mark the visit completed before recording payment")

                await cur.execute("SELECT id FROM payments WHERE appointment_id = %s", (payload.appointment_id,))
                if await cur.fetchone():
                    raise HTTPException(status_code=409, detail="Payment has already been recorded for this visit")

                await cur.execute(
                    """
                    INSERT INTO payments (appointment_id, actual_amount_rub, entered_by_telegram_id, note)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id, actual_amount_rub, entered_at
                    """,
                    (payload.appointment_id, payload.actual_amount_rub, admin["telegram_id"], payload.note),
                )
                payment = await cur.fetchone()

                if earned:
                    await cur.execute(
                        """
                        INSERT INTO coin_transactions
                          (client_id, payment_id, transaction_type, amount, balance_effect,
                           expires_at, created_by_telegram_id, description)
                        VALUES (%s, %s, 'earn', %s, %s, %s, %s, %s)
                        RETURNING id
                        """,
                        (
                            appointment["client_id"], payment["id"], earned, earned, expiry,
                            admin["telegram_id"],
                            f"Начисление за фактическую оплату {payload.actual_amount_rub} ₽",
                        ),
                    )
                    earn_transaction = await cur.fetchone()
                else:
                    earn_transaction = None

                await cur.execute(
                    """
                    INSERT INTO admin_audit_log (admin_telegram_id, action, entity_type, entity_id, details)
                    VALUES (%s, 'record_payment', 'payment', %s,
                            jsonb_build_object('appointment_id', %s, 'actual_amount_rub', %s, 'coins_earned', %s))
                    """,
                    (admin["telegram_id"], payment["id"], payload.appointment_id, payload.actual_amount_rub, earned),
                )

    return {
        "payment": {
            "id": payment["id"], "appointment_id": payload.appointment_id,
            "actual_amount_rub": payment["actual_amount_rub"],
            "entered_at": payment["entered_at"].isoformat(),
        },
        "coins_earned": earned,
        "coins_expire_at": expiry.isoformat() if earned else None,
    }


@router.get("/client/coins")
async def get_coin_balance(auth: dict = Depends(require_telegram_user)):
    async with await get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT id FROM clients WHERE telegram_id = %s", (auth["telegram_id"],))
            client = await cur.fetchone()
            if not client:
                return {"balance": 0, "expiring_lots": []}

            await cur.execute(
                """
                SELECT e.id, e.amount - COALESCE(SUM(c.amount), 0) AS remaining,
                       e.expires_at
                FROM coin_transactions e
                LEFT JOIN coin_lot_consumptions c ON c.earn_transaction_id = e.id
                WHERE e.client_id = %s AND e.transaction_type = 'earn'
                  AND e.expires_at > now()
                GROUP BY e.id
                HAVING e.amount - COALESCE(SUM(c.amount), 0) > 0
                ORDER BY e.expires_at
                """,
                (client["id"],),
            )
            lots = await cur.fetchall()
    return {
        "balance": sum(row["remaining"] for row in lots),
        "expiring_lots": [
            {"amount": row["remaining"], "expires_at": row["expires_at"].isoformat()}
            for row in lots
        ],
    }


@router.get("/client/coins/history")
async def get_coin_history(auth: dict = Depends(require_telegram_user)):
    async with await get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT id FROM clients WHERE telegram_id = %s", (auth["telegram_id"],))
            client = await cur.fetchone()
            if not client:
                return {"transactions": []}
            await cur.execute(
                """
                SELECT transaction_type, amount, description, created_at, expires_at
                FROM coin_transactions
                WHERE client_id = %s
                ORDER BY created_at DESC
                LIMIT 100
                """,
                (client["id"],),
            )
            rows = await cur.fetchall()
    return {"transactions": [{
        "type": r["transaction_type"], "amount": r["amount"],
        "description": r["description"], "created_at": r["created_at"].isoformat(),
        "expires_at": r["expires_at"].isoformat() if r["expires_at"] else None
    } for r in rows]}


@router.post("/client/coins/redeem")
async def redeem_coins(payload: CoinRedeem, auth: dict = Depends(require_telegram_user)):
    async with await get_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT id FROM clients WHERE telegram_id = %s FOR UPDATE",
                    (auth["telegram_id"],),
                )
                client = await cur.fetchone()
                if not client:
                    raise HTTPException(status_code=404, detail="Client profile not found")

                if payload.appointment_id is not None:
                    await cur.execute(
                        "SELECT id, client_id, status FROM appointments WHERE id = %s FOR UPDATE",
                        (payload.appointment_id,),
                    )
                    appointment = await cur.fetchone()
                    if not appointment or appointment["client_id"] != client["id"]:
                        raise HTTPException(status_code=404, detail="Appointment not found")
                    if appointment["status"] not in {"pending", "confirmed"}:
                        raise HTTPException(status_code=409, detail="Coins can only be used for an upcoming visit")

                await cur.execute(
                    """
                    SELECT e.id,
                           e.amount - COALESCE(
                             (SELECT SUM(c.amount) FROM coin_lot_consumptions c
                              WHERE c.earn_transaction_id = e.id), 0
                           ) AS remaining
                    FROM coin_transactions e
                    WHERE e.client_id = %s
                      AND e.transaction_type = 'earn'
                      AND e.expires_at > now()
                      AND e.amount > COALESCE(
                        (SELECT SUM(c.amount) FROM coin_lot_consumptions c
                         WHERE c.earn_transaction_id = e.id), 0
                      )
                    ORDER BY e.expires_at, e.created_at
                    FOR UPDATE OF e
                    """,
                    (client["id"],),
                )
                lots = await cur.fetchall()
                balance = sum(row["remaining"] for row in lots)
                if payload.amount > balance:
                    raise HTTPException(status_code=409, detail="Insufficient coin balance")

                await cur.execute(
                    """
                    INSERT INTO coin_transactions
                      (client_id, appointment_id, transaction_type, amount, balance_effect,
                       created_by_telegram_id, description)
                    VALUES (%s, %s, 'redeem', %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (client["id"], payload.appointment_id, -payload.amount, -payload.amount,
                     auth["telegram_id"], payload.description),
                )
                redemption = await cur.fetchone()

                left = payload.amount
                for lot in lots:
                    if left <= 0:
                        break
                    take = min(left, lot["remaining"])
                    await cur.execute(
                        """
                        INSERT INTO coin_lot_consumptions (earn_transaction_id, redeem_transaction_id, amount)
                        VALUES (%s, %s, %s)
                        """,
                        (lot["id"], redemption["id"], take),
                    )
                    left -= take
    return {"ok": True, "redeemed": payload.amount, "balance": balance - payload.amount}
