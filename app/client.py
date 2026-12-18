import random
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from uuid import UUID

from app.auth import require_telegram_user
from app.bonuses import coin_expiry_date
from app.config import settings
from app.database import get_connection

router = APIRouter(tags=["client-cabinet-and-wheel"])


async def require_admin(auth: dict = Depends(require_telegram_user)) -> dict:
    if auth["telegram_id"] not in settings.admin_ids:
        raise HTTPException(status_code=403, detail="Administrator access required")
    return auth


class WheelSpinRequest(BaseModel):
    request_id: UUID


class AdminCoinAdjustment(BaseModel):
    amount: int = Field(ne=0, ge=-1_000_000, le=1_000_000)
    description: str = Field(min_length=2, max_length=500)


def is_500_rub_coupon(title: str, description: str) -> bool:
    text = f"{title} {description}".lower().replace(" ", "")
    return "500₽" in text or "500руб" in text or "500р" in text


@router.get("/api/client/profile")
async def client_profile(auth: dict = Depends(require_telegram_user)):
    async with await get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT * FROM clients WHERE telegram_id=%s", (auth["telegram_id"],))
            client = await cur.fetchone()
            if not client:
                return {"client": None, "appointments": [], "payments": []}

            await cur.execute(
                """
                SELECT a.id, a.starts_at, a.ends_at, a.status, a.client_note,
                       COALESCE(json_agg(json_build_object(
                         'name', aps.service_name_snapshot,
                         'price_rub', aps.price_snapshot_rub,
                         'duration_minutes', aps.duration_snapshot_minutes
                       )) FILTER (WHERE aps.appointment_id IS NOT NULL), '[]'::json) AS services,
                       p.actual_amount_rub, p.entered_at
                FROM appointments a
                LEFT JOIN appointment_services aps ON aps.appointment_id=a.id
                LEFT JOIN payments p ON p.appointment_id=a.id
                WHERE a.client_id=%s
                GROUP BY a.id, p.actual_amount_rub, p.entered_at
                ORDER BY a.starts_at DESC
                LIMIT 100
                """,
                (client["id"],),
            )
            appointments = await cur.fetchall()
            await cur.execute(
                """
                SELECT COALESCE(SUM(e.amount - COALESCE(
                    (SELECT SUM(c.amount) FROM coin_lot_consumptions c
                     WHERE c.earn_transaction_id=e.id), 0
                )), 0) AS balance
                FROM coin_transactions e
                WHERE e.client_id=%s AND e.transaction_type='earn' AND e.expires_at>now()
                """,
                (client["id"],),
            )
            balance = (await cur.fetchone())["balance"]
            await cur.execute(
                """
                SELECT transaction_type, amount, description, created_at, expires_at
                FROM coin_transactions WHERE client_id=%s
                ORDER BY created_at DESC LIMIT 50
                """,
                (client["id"],),
            )
            history = await cur.fetchall()

    return {
        "client": {
            "telegram_id": client["telegram_id"], "username": client["telegram_username"],
            "first_name": client["first_name"], "last_name": client["last_name"],
            "phone": client["phone"], "created_at": client["created_at"].isoformat(),
        },
        "coin_balance": balance,
        "coin_history": [{
            "type": r["transaction_type"], "amount": r["amount"],
            "description": r["description"], "created_at": r["created_at"].isoformat(),
            "expires_at": r["expires_at"].isoformat() if r["expires_at"] else None,
        } for r in history],
        "appointments": [{
            "id": r["id"], "starts_at": r["starts_at"].isoformat(),
            "ends_at": r["ends_at"].isoformat(), "status": r["status"],
            "note": r["client_note"], "services": r["services"],
            "actual_amount_rub": r["actual_amount_rub"],
            "paid_at": r["entered_at"].isoformat() if r["entered_at"] else None,
        } for r in appointments],
    }


@router.post("/api/admin/clients/{telegram_id}/coins")
async def adjust_client_coins(
    telegram_id: int,
    payload: AdminCoinAdjustment,
    admin: dict = Depends(require_admin),
):
    async with await get_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("SELECT id FROM clients WHERE telegram_id=%s FOR UPDATE", (telegram_id,))
                client = await cur.fetchone()
                if not client:
                    raise HTTPException(status_code=404, detail="Client not found")

                expires_at = coin_expiry_date(datetime.now(timezone.utc)) if payload.amount > 0 else None
                if payload.amount > 0:
                    await cur.execute(
                        """
                        INSERT INTO coin_transactions
                          (client_id, transaction_type, amount, balance_effect, expires_at,
                           created_by_telegram_id, description)
                        VALUES (%s, 'earn', %s, %s, %s, %s, %s)
                        RETURNING id, created_at
                        """,
                        (client["id"], payload.amount, payload.amount, expires_at,
                         admin["telegram_id"], payload.description),
                    )
                    transaction = await cur.fetchone()
                else:
                    await cur.execute(
                        """
                        SELECT e.id,
                               e.amount - COALESCE(
                                 (SELECT SUM(c.amount) FROM coin_lot_consumptions c
                                  WHERE c.earn_transaction_id=e.id), 0
                               ) AS remaining
                        FROM coin_transactions e
                        WHERE e.client_id=%s AND e.transaction_type='earn'
                          AND e.expires_at>now()
                          AND e.amount > COALESCE(
                            (SELECT SUM(c.amount) FROM coin_lot_consumptions c
                             WHERE c.earn_transaction_id=e.id), 0
                          )
                        ORDER BY e.expires_at, e.created_at
                        FOR UPDATE OF e
                        """,
                        (client["id"],),
                    )
                    lots = await cur.fetchall()
                    balance = sum(row["remaining"] for row in lots)
                    deduction = abs(payload.amount)
                    if deduction > balance:
                        raise HTTPException(status_code=409, detail="Insufficient coin balance")
                    await cur.execute(
                        """
                        INSERT INTO coin_transactions
                          (client_id, transaction_type, amount, balance_effect,
                           created_by_telegram_id, description)
                        VALUES (%s, 'redeem', %s, %s, %s, %s)
                        RETURNING id, created_at
                        """,
                        (client["id"], -deduction, -deduction, admin["telegram_id"], payload.description),
                    )
                    transaction = await cur.fetchone()
                    left = deduction
                    for lot in lots:
                        if left <= 0:
                            break
                        take = min(left, lot["remaining"])
                        await cur.execute(
                            """
                            INSERT INTO coin_lot_consumptions
                              (earn_transaction_id, redeem_transaction_id, amount)
                            VALUES (%s, %s, %s)
                            """,
                            (lot["id"], transaction["id"], take),
                        )
                        left -= take
                await cur.execute(
                    """
                    INSERT INTO admin_audit_log
                      (admin_telegram_id, action, entity_type, entity_id, details)
                    VALUES (%s, 'adjust_coins', 'client', %s,
                            jsonb_build_object('telegram_id', %s, 'amount', %s, 'description', %s))
                    """,
                    (admin["telegram_id"], client["id"], telegram_id, payload.amount, payload.description),
                )
    return {"ok": True, "transaction_id": transaction["id"], "amount": payload.amount,
            "expires_at": expires_at.isoformat() if expires_at else None}


@router.post("/api/wheel/spins", status_code=201)
async def spin_wheel(payload: WheelSpinRequest, auth: dict = Depends(require_telegram_user)):
    user = auth["user"]
    now = datetime.now(timezone.utc)
    async with await get_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO clients (telegram_id, telegram_username, first_name, last_name)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (telegram_id) DO UPDATE SET
                      telegram_username=EXCLUDED.telegram_username,
                      first_name=EXCLUDED.first_name,
                      last_name=EXCLUDED.last_name,
                      updated_at=now()
                    RETURNING id
                    """,
                    (auth["telegram_id"], user.get("username"), user.get("first_name", ""),
                     user.get("last_name", "")),
                )
                client = await cur.fetchone()
                await cur.execute(
                    """
                    SELECT ws.id AS spin_id, ws.prize_id, ws.prize_title_snapshot,
                           ws.coins_awarded, ws.coins_expire_at,
                           COALESCE(wp.description, '') AS prize_description,
                           COALESCE(wp.color, '#8edcff') AS prize_color
                    FROM wheel_spins ws
                    LEFT JOIN wheel_prizes wp ON wp.id = ws.prize_id
                    WHERE ws.client_id = %s AND ws.request_id = %s
                    """,
                    (client["id"], payload.request_id),
                )
                existing = await cur.fetchone()
                if existing:
                    return {
                        "spin_id": existing["spin_id"],
                        "prize": {"id": existing["prize_id"], "title": existing["prize_title_snapshot"],
                                  "description": existing["prize_description"], "color": existing["prize_color"]},
                        "coins_awarded": existing["coins_awarded"],
                        "coins_expire_at": existing["coins_expire_at"].isoformat() if existing["coins_expire_at"] else None,
                        "replayed": True,
                    }

                await cur.execute(
                    """
                    SELECT id, title, description, color, weight
                    FROM wheel_prizes
                    WHERE is_active=TRUE AND weight>0
                      AND (max_wins IS NULL OR wins_count<max_wins)
                    ORDER BY id
                    FOR UPDATE
                    """
                )
                prizes = await cur.fetchall()
                if not prizes:
                    raise HTTPException(status_code=409, detail="No active prizes are available")

                prize = random.choices(prizes, weights=[float(p["weight"]) for p in prizes], k=1)[0]
                await cur.execute(
                    "UPDATE wheel_prizes SET wins_count=wins_count+1 WHERE id=%s",
                    (prize["id"],),
                )
                await cur.execute(
                    """
                    INSERT INTO wheel_spins (client_id, prize_id, prize_title_snapshot, request_id)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id, created_at
                    """,
                    (client["id"], prize["id"], prize["title"], payload.request_id),
                )
                spin = await cur.fetchone()

                coins_awarded = 0
                if is_500_rub_coupon(prize["title"], prize["description"]):
                    coins_awarded = 500
                    expiry = coin_expiry_date(now)
                    await cur.execute(
                        """
                        INSERT INTO coin_transactions
                          (client_id, transaction_type, amount, balance_effect, expires_at,
                           description)
                        VALUES (%s, 'earn', %s, %s, %s, %s)
                        """,
                        (client["id"], coins_awarded, coins_awarded, expiry,
                         "Приз колеса удачи: купон на 500 ₽"),
                    )
                else:
                    expiry = None
                await cur.execute(
                    "UPDATE wheel_spins SET coins_awarded = %s, coins_expire_at = %s WHERE id = %s",
                    (coins_awarded, expiry, spin["id"]),
                )
    return {
        "spin_id": spin["id"],
        "prize": {"id": prize["id"], "title": prize["title"],
                  "description": prize["description"], "color": prize["color"]},
        "coins_awarded": coins_awarded,
        "coins_expire_at": expiry.isoformat() if expiry else None,
        "replayed": False,
    }
