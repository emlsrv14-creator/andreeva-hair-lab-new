import logging
import random
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from uuid import UUID

from app.auth import require_telegram_user
from app.bonuses import calculate_coupon_coin_balance, coin_expiry_date
from app.config import settings
from app.database import get_connection

logger = logging.getLogger(__name__)

router = APIRouter(tags=["client-cabinet-and-wheel"])


async def require_admin(auth: dict = Depends(require_telegram_user)) -> dict:
    if auth["telegram_id"] not in settings.admin_ids:
        raise HTTPException(status_code=403, detail="Administrator access required")
    return auth


class WheelSpinRequest(BaseModel):
    request_id: UUID


class AdminCoinAdjustment(BaseModel):
    amount: int = Field(ge=-1_000_000, le=1_000_000)
    description: str = Field(min_length=2, max_length=500)

    @field_validator("amount")
    @classmethod
    def amount_must_not_be_zero(cls, value: int) -> int:
        if value == 0:
            raise ValueError("Coin adjustment amount cannot be zero")
        return value


MONEY_COUPON_RE = re.compile(
    r"(?<!\d)(\d{1,3}(?:[ \u00a0\u202f]\d{3})*|\d{1,7})"
    r"\s*(?:₽|руб(?:\.?|ля|лей|лям)?|р\.?)(?![а-яa-z])",
    re.IGNORECASE,
)


def money_coupon_amount(title: str, description: str) -> int:
    """Return the face value of a cash coupon; non-cash prizes return zero."""
    text = f"{title} {description}".replace("\u00a0", " ").replace("\u202f", " ")
    values = [
        int(match.group(1).replace(" ", ""))
        for match in MONEY_COUPON_RE.finditer(text)
    ]
    return max(values, default=0)


def is_500_rub_coupon(title: str, description: str) -> bool:
    """Backward-compatible helper for legacy 500 RUB coupon contract tests."""
    return money_coupon_amount(title, description) >= 500


@router.get("/api/client/profile")
async def client_profile(auth: dict = Depends(require_telegram_user)):
    async with get_connection() as conn:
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
            "marketing_consent": client["marketing_consent"],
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




class AdminClientNoteCreate(BaseModel):
    note: str = Field(min_length=1, max_length=2000)


@router.post("/api/admin/clients/{telegram_id}/notes")
async def create_admin_client_note(
    telegram_id: int,
    payload: AdminClientNoteCreate,
    admin: dict = Depends(require_admin),
):
    note = payload.note.strip()
    if not note:
        raise HTTPException(status_code=422, detail="Note cannot be empty")
    async with get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO client_admin_notes (client_id, admin_telegram_id, note)
                SELECT id, %s, %s FROM clients WHERE telegram_id=%s
                RETURNING id, note, created_at, admin_telegram_id
                """,
                (admin["telegram_id"], note, telegram_id),
            )
            row = await cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Client not found")
    return {
        "note": {
            "id": row["id"], "note": row["note"],
            "created_at": row["created_at"].isoformat(),
            "admin_telegram_id": row["admin_telegram_id"],
        }
    }


@router.put("/api/admin/clients/{telegram_id}/notes/{note_id}")
async def update_admin_client_note(
    telegram_id: int,
    note_id: int,
    payload: AdminClientNoteCreate,
    admin: dict = Depends(require_admin),
):
    note = payload.note.strip()
    if not note:
        raise HTTPException(status_code=422, detail="Note cannot be empty")
    async with get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                UPDATE client_admin_notes n
                SET note=%s
                FROM clients c
                WHERE n.id=%s AND n.client_id=c.id AND c.telegram_id=%s
                RETURNING n.id, n.note, n.created_at, n.admin_telegram_id
                """,
                (note, note_id, telegram_id),
            )
            row = await cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Note not found")
            await cur.execute(
                """
                INSERT INTO admin_audit_log (admin_telegram_id, action, entity_type, entity_id, details)
                VALUES (%s, 'client_note_updated', 'client_admin_note', %s,
                        jsonb_build_object('telegram_id', %s))
                """,
                (admin["telegram_id"], note_id, telegram_id),
            )
    return {"note": {
        "id": row["id"], "note": row["note"],
        "created_at": row["created_at"].isoformat(),
        "admin_telegram_id": row["admin_telegram_id"],
    }}


@router.delete("/api/admin/clients/{telegram_id}/notes/{note_id}")
async def delete_admin_client_note(
    telegram_id: int,
    note_id: int,
    admin: dict = Depends(require_admin),
):
    async with get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                DELETE FROM client_admin_notes n
                USING clients c
                WHERE n.id=%s AND n.client_id=c.id AND c.telegram_id=%s
                RETURNING n.id
                """,
                (note_id, telegram_id),
            )
            row = await cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Note not found")
            await cur.execute(
                """
                INSERT INTO admin_audit_log (admin_telegram_id, action, entity_type, entity_id, details)
                VALUES (%s, 'client_note_deleted', 'client_admin_note', %s,
                        jsonb_build_object('telegram_id', %s))
                """,
                (admin["telegram_id"], note_id, telegram_id),
            )
    return {"ok": True, "deleted_note_id": note_id}


class MarketingConsentUpdate(BaseModel):
    enabled: bool


@router.post("/api/client/marketing-consent")
async def update_marketing_consent(payload: MarketingConsentUpdate, auth: dict = Depends(require_telegram_user)):
    async with get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                UPDATE clients SET marketing_consent=%s, marketing_consent_updated_at=now(),
                    updated_at=now()
                WHERE telegram_id=%s
                RETURNING marketing_consent
                """,
                (payload.enabled, auth["telegram_id"]),
            )
            row = await cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Client profile not found")
    return {"marketing_consent": row["marketing_consent"]}


class MarketingBroadcastRequest(BaseModel):
    segment: str = Field(pattern="^(all|new|regular|vip|return)$")
    message: str = Field(min_length=1, max_length=4000)


async def _marketing_recipients(cur, segment: str):
    await cur.execute(
        """
        SELECT c.telegram_id
        FROM clients c
        LEFT JOIN LATERAL (
          SELECT COUNT(*) FILTER (WHERE a.status='completed')::int AS visits_count,
                 COUNT(*) FILTER (WHERE a.status='completed' AND a.starts_at >= now()-interval '90 days')::int AS recent_visits_count,
                 MAX(a.starts_at) FILTER (WHERE a.status='completed') AS last_visit_at
          FROM appointments a WHERE a.client_id=c.id
        ) v ON TRUE
        LEFT JOIN LATERAL (
          SELECT COALESCE(SUM(p.actual_amount_rub),0)::bigint AS total_spent_rub
          FROM appointments a JOIN payments p ON p.appointment_id=a.id
          WHERE a.client_id=c.id AND a.status='completed'
        ) p ON TRUE
        WHERE c.marketing_consent=TRUE
          AND (%s='all'
            OR (%s='new' AND COALESCE(v.visits_count,0)=0)
            OR (%s='regular' AND COALESCE(v.recent_visits_count,0)>=3)
            OR (%s='vip' AND COALESCE(p.total_spent_rub,0)>=30000)
            OR (%s='return' AND v.last_visit_at<=now()-interval '60 days'))
        ORDER BY c.telegram_id
        """,
        (segment, segment, segment, segment, segment),
    )
    return await cur.fetchall()


@router.post("/api/admin/marketing/preview")
async def preview_marketing_broadcast(payload: MarketingBroadcastRequest, admin: dict = Depends(require_admin)):
    async with get_connection() as conn:
        async with conn.cursor() as cur:
            recipients = await _marketing_recipients(cur, payload.segment)
    return {"segment": payload.segment, "eligible_count": len(recipients), "message": payload.message}


@router.post("/api/admin/marketing/send")
async def send_marketing_broadcast(payload: MarketingBroadcastRequest, admin: dict = Depends(require_admin)):
    if not settings.telegram_bot_token:
        raise HTTPException(status_code=503, detail="Telegram bot is not configured")
    from aiogram import Bot
    async with get_connection() as conn:
        async with conn.cursor() as cur:
            recipients = await _marketing_recipients(cur, payload.segment)
    bot = Bot(token=settings.telegram_bot_token)
    sent = 0
    failed = 0
    try:
        for recipient in recipients:
            try:
                await bot.send_message(chat_id=recipient["telegram_id"], text=payload.message)
                sent += 1
            except Exception:
                failed += 1
                logger.exception("Marketing broadcast failed for Telegram ID %s", recipient["telegram_id"])
    finally:
        await bot.session.close()
    async with get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO admin_audit_log (admin_telegram_id, action, entity_type, details)
                VALUES (%s, 'marketing_broadcast', 'client_segment',
                        jsonb_build_object('segment', %s, 'sent', %s, 'failed', %s))
                """,
                (admin["telegram_id"], payload.segment, sent, failed),
            )
    return {"ok": True, "sent": sent, "failed": failed, "eligible": len(recipients)}


@router.post("/api/admin/clients/{telegram_id}/coins")
async def adjust_client_coins(
    telegram_id: int,
    payload: AdminCoinAdjustment,
    admin: dict = Depends(require_admin),
):
    async with get_connection() as conn:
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


@router.get("/api/wheel/prizes")
async def public_wheel_prizes():
    """Return the active, currently eligible prizes used to draw the client wheel."""
    async with get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute("""
                SELECT id, title, description, color, sort_order
                FROM wheel_prizes
                WHERE is_active=TRUE AND weight>0
                  AND (max_wins IS NULL OR wins_count<max_wins)
                ORDER BY sort_order, id
            """)
            rows = await cur.fetchall()
    return {"prizes": [
        {"id": row["id"], "title": row["title"], "description": row["description"],
         "color": row["color"] or "#8edcff"}
        for row in rows
    ]}


@router.post("/api/wheel/spins", status_code=201)
async def spin_wheel(payload: WheelSpinRequest, auth: dict = Depends(require_telegram_user)):
    user = auth["user"]
    now = datetime.now(timezone.utc)
    async with get_connection() as conn:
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

                coins_awarded = money_coupon_amount(prize["title"], prize["description"])
                if coins_awarded > 0:
                    expiry = coin_expiry_date(now)
                    await cur.execute(
                        """
                        INSERT INTO coin_transactions
                          (client_id, wheel_spin_id, transaction_type, amount, balance_effect,
                           expires_at, description)
                        VALUES (%s, %s, 'earn', %s, %s, %s, %s)
                        """,
                        (client["id"], spin["id"], coins_awarded, coins_awarded, expiry,
                         f"Приз колеса удачи: денежный купон на {coins_awarded} ₽"),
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


def normalize_client_search_query(value: str) -> str:
    query = value.strip()
    if query.startswith("@"):
        query = query[1:].strip()
    return query


@router.get("/api/admin/clients/search")
async def search_clients(
    q: str = "",
    segment: str = "all",
    limit: int = 30,
    admin: dict = Depends(require_admin),
):
    query = normalize_client_search_query(q)
    if len(q) > 100:
        raise HTTPException(status_code=422, detail="Search query is too long")
    allowed_segments = {"all", "new", "regular", "vip", "return"}
    if segment not in allowed_segments:
        raise HTTPException(status_code=422, detail="Invalid client segment")
    limit = max(1, min(limit, 50))
    async with get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT c.telegram_id, c.telegram_username, c.first_name, c.last_name,
                       c.phone, c.created_at,
                       COALESCE(v.visits_count, 0) AS visits_count,
                       COALESCE(v.recent_visits_count, 0) AS recent_visits_count,
                       COALESCE(p.total_spent_rub, 0) AS total_spent_rub,
                       v.last_visit_at,
                       COALESCE(coins.earned, 0) AS coins_earned,
                       COALESCE(coins.spent, 0) AS coins_spent,
                       COALESCE(coins.balance, 0) AS coin_balance
                FROM clients c
                LEFT JOIN LATERAL (
                    SELECT COUNT(*)::int AS visits_count,
                           COUNT(*) FILTER (WHERE a.starts_at >= now() - interval '90 days')::int
                             AS recent_visits_count,
                           MAX(a.starts_at) AS last_visit_at
                    FROM appointments a
                    WHERE a.client_id=c.id AND a.status='completed'
                ) v ON TRUE
                LEFT JOIN LATERAL (
                    SELECT COALESCE(SUM(p.actual_amount_rub), 0)::int AS total_spent_rub
                    FROM appointments a JOIN payments p ON p.appointment_id=a.id
                    WHERE a.client_id=c.id AND a.status='completed'
                ) p ON TRUE
                LEFT JOIN LATERAL (
                    SELECT
                      COALESCE(SUM(CASE WHEN ct.transaction_type='earn' THEN ct.amount ELSE 0 END),0)::int AS earned,
                      COALESCE(SUM(CASE WHEN ct.transaction_type='redeem' THEN ABS(ct.amount) ELSE 0 END),0)::int AS spent,
                      COALESCE(SUM(CASE WHEN ct.transaction_type='earn' AND ct.expires_at>now()
                        THEN ct.amount-COALESCE((SELECT SUM(clc.amount) FROM coin_lot_consumptions clc
                          WHERE clc.earn_transaction_id=ct.id),0) ELSE 0 END),0)::int AS balance
                    FROM coin_transactions ct WHERE ct.client_id=c.id
                ) coins ON TRUE
                WHERE (%s = '' OR c.telegram_id::text ILIKE %s
                    OR COALESCE(c.telegram_username,'') ILIKE %s
                    OR COALESCE(c.first_name,'') ILIKE %s
                    OR COALESCE(c.last_name,'') ILIKE %s
                    OR (COALESCE(c.first_name,'') || ' ' || COALESCE(c.last_name,'')) ILIKE %s)
                  AND (
                    %s = 'all'
                    OR (%s = 'new' AND COALESCE(v.visits_count, 0) = 0)
                    OR (%s = 'regular' AND COALESCE(v.recent_visits_count, 0) >= 3)
                    OR (%s = 'vip' AND COALESCE(p.total_spent_rub, 0) >= 30000)
                    OR (%s = 'return' AND v.last_visit_at <= now() - interval '60 days')
                  )
                ORDER BY v.last_visit_at DESC NULLS LAST, c.created_at DESC
                LIMIT %s
                """,
                (query, f"%{query}%", f"%{query}%", f"%{query}%", f"%{query}%",
                 f"%{query}%", segment, segment, segment, segment, segment, limit),
            )
            rows = await cur.fetchall()
    clients = []
    for row in rows:
        segments = []
        if row["visits_count"] == 0:
            segments.append("new")
        if row["recent_visits_count"] >= 3:
            segments.append("regular")
        if row["total_spent_rub"] >= 30000:
            segments.append("vip")
        if row["last_visit_at"] and (datetime.now(timezone.utc) - row["last_visit_at"].replace(tzinfo=timezone.utc)).days >= 60:
            segments.append("return")
        clients.append({
        "telegram_id": row["telegram_id"],
        "username": row["telegram_username"],
        "first_name": row["first_name"],
        "last_name": row["last_name"],
        "phone": row["phone"],
        "created_at": row["created_at"].isoformat(),
        "visits_count": row["visits_count"],
        "recent_visits_count": row["recent_visits_count"],
        "total_spent_rub": row["total_spent_rub"],
        "segments": segments,
        "last_visit_at": row["last_visit_at"].isoformat() if row["last_visit_at"] else None,
        "coins_earned": row["coins_earned"],
        "coins_spent": row["coins_spent"],
        "coin_balance": row["coin_balance"],
    })
    return {"clients": clients}


@router.get("/api/admin/money-coupons")
async def admin_money_coupons(
    q: str = "",
    status: str = "all",
    limit: int = 200,
    offset: int = 0,
    admin: dict = Depends(require_admin),
):
    """Return a searchable, global ledger of cash coupons won on the wheel."""
    if len(q) > 100:
        raise HTTPException(status_code=422, detail="Search query is too long")
    allowed_statuses = {"all", "available", "partially_used", "used", "expired", "untracked"}
    if status not in allowed_statuses:
        raise HTTPException(status_code=422, detail="Invalid coupon status")
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    query = normalize_client_search_query(q)
    pattern = f"%{query}%"

    async with get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT ws.id AS spin_id, ws.prize_title_snapshot, ws.created_at AS won_at,
                       ws.coins_awarded AS nominal_rub,
                       c.telegram_id, c.telegram_username, c.first_name, c.last_name, c.phone,
                       e.amount AS ledger_awarded,
                       COALESCE(consumed.coins_spent, 0)::int AS ledger_spent,
                       COALESCE(e.expires_at, ws.coins_expire_at) AS expires_at
                FROM wheel_spins ws
                JOIN clients c ON c.id=ws.client_id
                LEFT JOIN coin_transactions e
                  ON e.wheel_spin_id=ws.id AND e.transaction_type='earn'
                LEFT JOIN LATERAL (
                    SELECT SUM(clc.amount) AS coins_spent
                    FROM coin_lot_consumptions clc
                    WHERE clc.earn_transaction_id=e.id
                ) consumed ON TRUE
                WHERE COALESCE(ws.coins_awarded, 0)>0
                  AND (%s='' OR c.telegram_id::text ILIKE %s
                    OR COALESCE(c.telegram_username,'') ILIKE %s
                    OR COALESCE(c.first_name,'') ILIKE %s
                    OR COALESCE(c.last_name,'') ILIKE %s
                    OR (COALESCE(c.first_name,'') || ' ' || COALESCE(c.last_name,'')) ILIKE %s
                    OR COALESCE(ws.prize_title_snapshot,'') ILIKE %s)
                ORDER BY ws.created_at DESC, ws.id DESC
                LIMIT 5000
                """,
                (query, pattern, pattern, pattern, pattern, pattern, pattern),
            )
            rows = await cur.fetchall()

    coupons = []
    for row in rows:
        expiry = row["expires_at"]
        tracked_award = row["ledger_awarded"]
        spent = row["ledger_spent"] if tracked_award is not None else None
        remaining, coupon_status = calculate_coupon_coin_balance(
            tracked_award, spent or 0, expiry
        )
        coupons.append({
            "spin_id": row["spin_id"],
            "prize_title": row["prize_title_snapshot"],
            "won_at": row["won_at"].isoformat(),
            "nominal_rub": row["nominal_rub"],
            "coins_awarded": row["nominal_rub"],
            "coins_spent": spent,
            "coins_remaining": remaining,
            "expires_at": expiry.isoformat() if expiry else None,
            "status": coupon_status,
            "telegram_id": row["telegram_id"],
            "username": row["telegram_username"],
            "first_name": row["first_name"],
            "last_name": row["last_name"],
            "phone": row["phone"],
        })

    if status != "all":
        coupons = [coupon for coupon in coupons if coupon["status"] == status]

    total_count = len(coupons)
    stats = {
        "issued_count": total_count,
        "nominal_value_rub": sum(item["nominal_rub"] or 0 for item in coupons),
        "coins_awarded": sum(item["coins_awarded"] or 0 for item in coupons),
        "coins_spent": sum(item["coins_spent"] or 0 for item in coupons),
        "coins_remaining": sum(item["coins_remaining"] or 0 for item in coupons),
        "untracked_count": sum(item["status"] == "untracked" for item in coupons),
    }
    return {
        "coupons": coupons[offset:offset + limit],
        "total": total_count,
        "limit": limit,
        "offset": offset,
        "stats": stats,
    }


@router.get("/api/admin/clients/{telegram_id}/summary")
async def admin_client_summary(telegram_id: int, admin: dict = Depends(require_admin)):
    async with get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT * FROM clients WHERE telegram_id=%s", (telegram_id,))
            client = await cur.fetchone()
            if not client:
                raise HTTPException(status_code=404, detail="Client not found")
            await cur.execute(
                """
                SELECT COUNT(*) FILTER (WHERE a.status='completed')::int AS visits_count,
                       COALESCE((SELECT SUM(p.actual_amount_rub)
                                 FROM appointments paid_a JOIN payments p ON p.appointment_id=paid_a.id
                                 WHERE paid_a.client_id=%s AND paid_a.status='completed'),0)::int AS total_spent_rub,
                       COALESCE((SELECT COUNT(*)
                                 FROM appointments paid_a JOIN payments p ON p.appointment_id=paid_a.id
                                 WHERE paid_a.client_id=%s AND paid_a.status='completed'),0)::int AS paid_visits_count,
                       MAX(a.starts_at) FILTER (WHERE a.status='completed') AS last_visit_at
                FROM appointments a
                WHERE a.client_id=%s
                """,
                (client["id"], client["id"], client["id"]),
            )
            stats = await cur.fetchone()
            await cur.execute(
                """
                SELECT aps.service_name_snapshot AS name, COUNT(*)::int AS times,
                       COALESCE(SUM(aps.price_snapshot_rub),0)::int AS listed_value_rub
                FROM appointment_services aps
                JOIN appointments a ON a.id=aps.appointment_id
                WHERE a.client_id=%s AND a.status='completed'
                GROUP BY aps.service_name_snapshot ORDER BY times DESC, name
                """,
                (client["id"],),
            )
            services = await cur.fetchall()
            await cur.execute(
                """
                SELECT COALESCE(SUM(CASE WHEN transaction_type='earn' THEN amount ELSE 0 END),0)::int AS earned,
                       COALESCE(SUM(CASE WHEN transaction_type='redeem' THEN ABS(amount) ELSE 0 END),0)::int AS spent,
                       COALESCE(SUM(CASE WHEN transaction_type='redeem' AND appointment_id IS NOT NULL
                         THEN ABS(amount) ELSE 0 END),0)::int AS appointment_discount_coins,
                       COUNT(DISTINCT appointment_id) FILTER (
                         WHERE transaction_type='redeem' AND appointment_id IS NOT NULL
                       )::int AS coin_discounted_visits,
                       COALESCE(SUM(CASE WHEN transaction_type='earn' AND expires_at>now()
                         THEN amount-COALESCE((SELECT SUM(c.amount) FROM coin_lot_consumptions c
                           WHERE c.earn_transaction_id=coin_transactions.id),0) ELSE 0 END),0)::int AS balance
                FROM coin_transactions WHERE client_id=%s
                """,
                (client["id"],),
            )
            coins = await cur.fetchone()
            await cur.execute(
                """
                SELECT a.id, a.starts_at, a.ends_at, a.status, a.client_note, a.admin_note,
                       p.actual_amount_rub,
                       COALESCE(json_agg(json_build_object(
                         'name', aps.service_name_snapshot,
                         'price_rub', aps.price_snapshot_rub,
                         'duration_minutes', aps.duration_snapshot_minutes
                       )) FILTER (WHERE aps.appointment_id IS NOT NULL), '[]'::json) AS services
                FROM appointments a
                LEFT JOIN payments p ON p.appointment_id=a.id
                LEFT JOIN appointment_services aps ON aps.appointment_id=a.id
                WHERE a.client_id=%s
                GROUP BY a.id, p.actual_amount_rub
                ORDER BY a.starts_at DESC LIMIT 100
                """,
                (client["id"],),
            )
            appointments = await cur.fetchall()
            await cur.execute(
                "SELECT COUNT(*)::int AS spins_count FROM wheel_spins WHERE client_id=%s",
                (client["id"],),
            )
            spins = await cur.fetchone()
            await cur.execute(
                """
                SELECT id, note, created_at, admin_telegram_id
                FROM client_admin_notes
                WHERE client_id=%s
                ORDER BY created_at DESC
                LIMIT 100
                """,
                (client["id"],),
            )
            admin_note_rows = await cur.fetchall()
            await cur.execute(
                """
                SELECT transaction_type, amount, description, created_at, expires_at,
                       appointment_id, wheel_spin_id
                FROM coin_transactions
                WHERE client_id=%s
                ORDER BY created_at DESC
                LIMIT 100
                """,
                (client["id"],),
            )
            coin_history_rows = await cur.fetchall()
            await cur.execute(
                """
                SELECT ws.id, ws.prize_title_snapshot, ws.created_at,
                       ws.coins_awarded, e.amount AS ledger_awarded,
                       COALESCE(consumed.coins_spent, 0)::int AS ledger_spent,
                       e.expires_at AS ledger_expires_at,
                       ws.coins_expire_at AS recorded_expires_at
                FROM wheel_spins ws
                LEFT JOIN coin_transactions e
                  ON e.wheel_spin_id = ws.id AND e.transaction_type = 'earn'
                LEFT JOIN LATERAL (
                    SELECT SUM(c.amount) AS coins_spent
                    FROM coin_lot_consumptions c
                    WHERE c.earn_transaction_id = e.id
                ) consumed ON TRUE
                WHERE ws.client_id = %s AND COALESCE(ws.coins_awarded, 0) > 0
                ORDER BY ws.created_at DESC
                LIMIT 200
                """
                ,
                (client["id"],),
            )
            coupon_rows = await cur.fetchall()
            await cur.execute(
                """
                WITH coupon_lots AS (
                  SELECT ws.id,
                         COALESCE(ws.coins_awarded, 0)::bigint AS nominal,
                         e.id AS earn_id,
                         COALESCE(e.amount, ws.coins_awarded, 0)::bigint AS awarded,
                         COALESCE(consumed.spent, 0)::bigint AS spent,
                         COALESCE(e.expires_at, ws.coins_expire_at) AS expires_at
                  FROM wheel_spins ws
                  LEFT JOIN coin_transactions e
                    ON e.wheel_spin_id = ws.id AND e.transaction_type = 'earn'
                  LEFT JOIN LATERAL (
                    SELECT SUM(c.amount) AS spent
                    FROM coin_lot_consumptions c
                    WHERE c.earn_transaction_id = e.id
                  ) consumed ON TRUE
                  WHERE ws.client_id = %s AND COALESCE(ws.coins_awarded, 0) > 0
                )
                SELECT COUNT(*)::int AS issued_count,
                       COALESCE(SUM(nominal), 0)::bigint AS nominal_value_rub,
                       COALESCE(SUM(spent), 0)::bigint AS coins_spent,
                       COALESCE(SUM(GREATEST(awarded - spent, 0))
                         FILTER (WHERE earn_id IS NOT NULL AND expires_at > now()), 0)::bigint
                         AS coins_remaining,
                       COUNT(*) FILTER (WHERE earn_id IS NULL)::int AS untracked_count
                FROM coupon_lots
                """,
                (client["id"],),
            )
            coupon_totals = await cur.fetchone()

    coupons = []
    for row in coupon_rows:
        expiry = row["ledger_expires_at"] or row["recorded_expires_at"]
        tracked_award = row["ledger_awarded"]
        spent = row["ledger_spent"] if tracked_award is not None else None
        remaining, status = calculate_coupon_coin_balance(tracked_award, spent or 0, expiry)
        coupons.append({
            "spin_id": row["id"],
            "prize_title": row["prize_title_snapshot"],
            "won_at": row["created_at"].isoformat(),
            "nominal_rub": row["coins_awarded"],
            "coins_awarded": row["coins_awarded"],
            "coins_spent": spent,
            "coins_remaining": remaining,
            "expires_at": expiry.isoformat() if expiry else None,
            "status": status,
            "ledger_tracked": tracked_award is not None,
        })
    coupon_stats = {
        "issued_count": coupon_totals["issued_count"],
        "nominal_value_rub": coupon_totals["nominal_value_rub"],
        "coins_spent": coupon_totals["coins_spent"],
        "coins_remaining": coupon_totals["coins_remaining"],
        "untracked_count": coupon_totals["untracked_count"],
    }
    return {
        "client": {
            "telegram_id": client["telegram_id"], "username": client["telegram_username"],
            "first_name": client["first_name"], "last_name": client["last_name"],
            "phone": client["phone"], "created_at": client["created_at"].isoformat(),
        },
        "stats": {
            "visits_count": stats["visits_count"],
            "paid_visits_count": stats["paid_visits_count"],
            "total_spent_rub": stats["total_spent_rub"],
            "average_check_rub": round(stats["total_spent_rub"] / stats["paid_visits_count"])
                if stats["paid_visits_count"] else 0,
            "last_visit_at": stats["last_visit_at"].isoformat() if stats["last_visit_at"] else None,
            "coins_earned": coins["earned"], "coins_spent": coins["spent"],
            "appointment_discount_coins": coins["appointment_discount_coins"],
            "coin_discounted_visits": coins["coin_discounted_visits"],
            "coin_balance": coins["balance"], "wheel_spins_count": spins["spins_count"],
        },
        "coupon_stats": coupon_stats,
        "money_coupons": coupons,
        "admin_notes": [{
            "id": row["id"], "note": row["note"],
            "created_at": row["created_at"].isoformat(),
            "admin_telegram_id": row["admin_telegram_id"],
        } for row in admin_note_rows],
        "coin_history": [{
            "type": row["transaction_type"],
            "amount": row["amount"],
            "description": row["description"],
            "created_at": row["created_at"].isoformat(),
            "expires_at": row["expires_at"].isoformat() if row["expires_at"] else None,
            "appointment_id": row["appointment_id"],
            "wheel_spin_id": row["wheel_spin_id"],
        } for row in coin_history_rows],
        "services": [{"name": row["name"], "times": row["times"],
                      "listed_value_rub": row["listed_value_rub"]} for row in services],
        "appointments": [{
            "id": row["id"], "starts_at": row["starts_at"].isoformat(),
            "ends_at": row["ends_at"].isoformat(), "status": row["status"],
            "client_note": row["client_note"], "admin_note": row["admin_note"],
            "actual_amount_rub": row["actual_amount_rub"], "services": row["services"],
        } for row in appointments],
    }
