from datetime import date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.auth import require_telegram_user
from app.config import settings
from app.database import get_connection

router = APIRouter(prefix="/api/admin/analytics", tags=["admin-analytics"])
BUSINESS_TZ = ZoneInfo("Europe/Moscow")


class ExpenseCreate(BaseModel):
    amount_rub: int = Field(gt=0, le=100_000_000)
    category: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=500)
    expense_date: date


async def require_admin(auth: dict = Depends(require_telegram_user)) -> dict:
    if auth["telegram_id"] not in settings.admin_ids:
        from fastapi import HTTPException
        raise HTTPException(status_code=403, detail="Administrator access required")
    return auth


def analytics_period_range(period: Literal["day", "week", "month"], today=None):
    local_today = today or datetime.now(BUSINESS_TZ).date()
    if period == "day":
        start_day = local_today
    elif period == "week":
        start_day = local_today - timedelta(days=local_today.weekday())
    else:
        start_day = local_today.replace(day=1)
    end_day = local_today + timedelta(days=1)
    return (
        datetime.combine(start_day, time.min, tzinfo=BUSINESS_TZ),
        datetime.combine(end_day, time.min, tzinfo=BUSINESS_TZ),
    )


def analytics_previous_period_range(start_at, end_at):
    """Return the immediately preceding interval of equal duration."""
    duration = end_at - start_at
    return start_at - duration, start_at


def calculate_net_profit(revenue_rub: int, expenses_rub: int) -> int:
    """Cash-based result: recorded actual payments minus recorded expenses."""
    return int(revenue_rub) - int(expenses_rub)


def serialize_service_analytics(row: dict) -> dict:
    procedure_count = int(row["procedure_count"])
    listed_value = int(row["listed_value_rub"])
    return {
        "name": row["name"],
        "procedure_count": procedure_count,
        "visits": int(row["visits"]),
        "listed_value_rub": listed_value,
        "average_listed_price_rub": round(listed_value / procedure_count) if procedure_count else 0,
    }


def serialize_money_coupon_analytics(row: dict) -> dict:
    count = int(row["money_coupons_issued"])
    total_value = int(row["money_coupon_value_rub"])
    average_value = float(row["average_money_coupon_rub"])
    return {
        "money_coupons_issued": count,
        "money_coupon_value_rub": total_value,
        "average_money_coupon_rub": average_value,
    }


def serialize_money_coupon_usage(row: dict) -> dict:
    return {
        "money_coupons_used": int(row["money_coupons_used"]),
        "money_coupon_coins_redeemed": int(row["money_coupon_coins_redeemed"]),
        "money_coupon_coins_remaining": int(row["money_coupon_coins_remaining"]),
        "money_coupon_redemption_transactions": int(row["money_coupon_redemption_transactions"]),
        "money_coupon_clients_used": int(row["money_coupon_clients_used"]),
    }


@router.post("/expenses", status_code=201)
async def create_business_expense(
    payload: ExpenseCreate,
    admin: dict = Depends(require_admin),
):
    category = payload.category.strip()
    description = payload.description.strip()
    if len(category) < 2:
        raise HTTPException(status_code=422, detail="Expense category is required")
    async with await get_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO business_expenses
                      (amount_rub, category, description, expense_date, created_by_telegram_id)
                    VALUES (%s, %s, %s, %s, %s)
                    RETURNING id, amount_rub, category, description, expense_date, created_at
                    """,
                    (payload.amount_rub, category, description, payload.expense_date, admin["telegram_id"]),
                )
                row = await cur.fetchone()
                await cur.execute(
                    """
                    INSERT INTO admin_audit_log
                      (admin_telegram_id, action, entity_type, entity_id, details)
                    VALUES (%s, 'create_expense', 'business_expense', %s,
                            jsonb_build_object('amount_rub', %s, 'category', %s, 'expense_date', %s))
                    """,
                    (admin["telegram_id"], row["id"], row["amount_rub"], row["category"], row["expense_date"].isoformat()),
                )
    return {"expense": {
        "id": row["id"], "amount_rub": row["amount_rub"], "category": row["category"],
        "description": row["description"], "expense_date": row["expense_date"].isoformat(),
        "created_at": row["created_at"].isoformat(),
    }}


@router.get("/expenses")
async def list_business_expenses(
    period: Literal["day", "week", "month"] = Query(default="month"),
    admin: dict = Depends(require_admin),
):
    start_at, end_at = analytics_period_range(period)
    async with await get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT id, amount_rub, category, description, expense_date, created_at
                FROM business_expenses
                WHERE expense_date >= %s AND expense_date < %s
                ORDER BY expense_date DESC, created_at DESC
                LIMIT 200
                """,
                (start_at.date(), end_at.date()),
            )
            rows = await cur.fetchall()
    return {"expenses": [{
        "id": row["id"], "amount_rub": row["amount_rub"], "category": row["category"],
        "description": row["description"], "expense_date": row["expense_date"].isoformat(),
        "created_at": row["created_at"].isoformat(),
    } for row in rows]}


@router.delete("/expenses/{expense_id}")
async def delete_business_expense(
    expense_id: int,
    admin: dict = Depends(require_admin),
):
    async with await get_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    DELETE FROM business_expenses
                    WHERE id = %s
                    RETURNING id, amount_rub, category
                    """,
                    (expense_id,),
                )
                row = await cur.fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="Expense not found")
                await cur.execute(
                    """
                    INSERT INTO admin_audit_log
                      (admin_telegram_id, action, entity_type, entity_id, details)
                    VALUES (%s, 'delete_expense', 'business_expense', %s,
                            jsonb_build_object('amount_rub', %s, 'category', %s))
                    """,
                    (admin["telegram_id"], row["id"], row["amount_rub"], row["category"]),
                )
    return {"ok": True, "deleted_id": expense_id}


@router.get("")
async def get_business_analytics(
    period: Literal["day", "week", "month"] = Query(default="month"),
    admin: dict = Depends(require_admin),
):
    start_at, end_at = analytics_period_range(period)
    async with await get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT COALESCE(SUM(p.actual_amount_rub), 0)::bigint AS revenue,
                       COUNT(p.id)::int AS paid_visits,
                       COALESCE(AVG(p.actual_amount_rub), 0)::numeric(12,2) AS average_check
                FROM payments p
                WHERE p.entered_at >= %s AND p.entered_at < %s
                """,
                (start_at, end_at),
            )
            revenue = await cur.fetchone()

            previous_start, previous_end = analytics_previous_period_range(start_at, end_at)
            await cur.execute(
                """
                SELECT COALESCE(SUM(actual_amount_rub), 0)::bigint AS revenue
                FROM payments
                WHERE entered_at >= %s AND entered_at < %s
                """,
                (previous_start, previous_end),
            )
            previous_revenue = await cur.fetchone()
            previous_revenue_rub = previous_revenue["revenue"]

            await cur.execute(
                """
                SELECT COALESCE(SUM(amount_rub), 0)::bigint AS expenses
                FROM business_expenses
                WHERE expense_date >= %s AND expense_date < %s
                """,
                (start_at.date(), end_at.date()),
            )
            expenses = await cur.fetchone()
            net_profit_rub = calculate_net_profit(revenue["revenue"], expenses["expenses"])
            revenue_change_percent = (
                round((revenue["revenue"] - previous_revenue_rub) / previous_revenue_rub * 100, 1)
                if previous_revenue_rub else None
            )

            await cur.execute(
                """
                SELECT COUNT(*)::int AS visits,
                       COUNT(DISTINCT a.client_id)::int AS visiting_clients
                FROM appointments a
                WHERE a.status='completed' AND a.starts_at >= %s AND a.starts_at < %s
                """,
                (start_at, end_at),
            )
            visits = await cur.fetchone()

            await cur.execute(
                """
                SELECT COUNT(*)::int AS new_clients
                FROM clients
                WHERE created_at >= %s AND created_at < %s
                """,
                (start_at, end_at),
            )
            new_clients = await cur.fetchone()

            await cur.execute(
                """
                SELECT COUNT(DISTINCT a.client_id)::int AS returning_clients
                FROM appointments a
                WHERE a.status='completed' AND a.starts_at >= %s AND a.starts_at < %s
                  AND EXISTS (
                    SELECT 1 FROM appointments previous
                    WHERE previous.client_id=a.client_id
                      AND previous.status='completed'
                      AND previous.starts_at < %s
                  )
                """,
                (start_at, end_at, start_at),
            )
            returning = await cur.fetchone()

            await cur.execute(
                """
                SELECT
                  COALESCE(SUM(CASE WHEN transaction_type='earn' THEN amount ELSE 0 END),0)::bigint AS earned,
                  COALESCE(SUM(CASE WHEN transaction_type='redeem' THEN ABS(amount) ELSE 0 END),0)::bigint AS spent,
                  COALESCE(SUM(CASE WHEN transaction_type='redeem' AND appointment_id IS NOT NULL THEN ABS(amount) ELSE 0 END),0)::bigint AS appointment_spent,
                  COUNT(DISTINCT appointment_id) FILTER (WHERE transaction_type='redeem' AND appointment_id IS NOT NULL)::int AS coin_discounted_visits
                FROM coin_transactions
                WHERE created_at >= %s AND created_at < %s
                """,
                (start_at, end_at),
            )
            coins = await cur.fetchone()

            await cur.execute(
                """
                SELECT COUNT(*)::int AS money_coupons_issued,
                       COALESCE(SUM(coins_awarded),0)::bigint AS money_coupon_value_rub,
                       COALESCE(AVG(coins_awarded),0)::numeric(12,2) AS average_money_coupon_rub
                FROM wheel_spins
                WHERE created_at >= %s AND created_at < %s AND coins_awarded > 0
                """,
                (start_at, end_at),
            )
            coupons = await cur.fetchone()

            await cur.execute(
                """
                SELECT
                  (SELECT COUNT(DISTINCT e.wheel_spin_id)::int
                   FROM coin_transactions e
                   JOIN coin_lot_consumptions c ON c.earn_transaction_id = e.id
                   JOIN coin_transactions r ON r.id = c.redeem_transaction_id
                   WHERE e.transaction_type = 'earn' AND e.wheel_spin_id IS NOT NULL
                     AND r.transaction_type = 'redeem' AND r.created_at >= %s AND r.created_at < %s
                  ) AS money_coupons_used,
                  (SELECT COALESCE(SUM(c.amount), 0)::bigint
                   FROM coin_transactions e
                   JOIN coin_lot_consumptions c ON c.earn_transaction_id = e.id
                   JOIN coin_transactions r ON r.id = c.redeem_transaction_id
                   WHERE e.transaction_type = 'earn' AND e.wheel_spin_id IS NOT NULL
                     AND r.transaction_type = 'redeem' AND r.created_at >= %s AND r.created_at < %s
                  ) AS money_coupon_coins_redeemed,
                  (SELECT COALESCE(SUM(e.amount - COALESCE(
                      (SELECT SUM(c.amount) FROM coin_lot_consumptions c
                       WHERE c.earn_transaction_id = e.id), 0
                    )), 0)::bigint
                   FROM coin_transactions e
                   WHERE e.transaction_type = 'earn' AND e.wheel_spin_id IS NOT NULL
                     AND e.expires_at > now()
                  ) AS money_coupon_coins_remaining,
                  (SELECT COUNT(DISTINCT r.id)::int
                   FROM coin_transactions e
                   JOIN coin_lot_consumptions c ON c.earn_transaction_id = e.id
                   JOIN coin_transactions r ON r.id = c.redeem_transaction_id
                   WHERE e.transaction_type = 'earn' AND e.wheel_spin_id IS NOT NULL
                     AND r.transaction_type = 'redeem' AND r.created_at >= %s AND r.created_at < %s
                  ) AS money_coupon_redemption_transactions,
                  (SELECT COUNT(DISTINCT r.client_id)::int
                   FROM coin_transactions e
                   JOIN coin_lot_consumptions c ON c.earn_transaction_id = e.id
                   JOIN coin_transactions r ON r.id = c.redeem_transaction_id
                   WHERE e.transaction_type = 'earn' AND e.wheel_spin_id IS NOT NULL
                     AND r.transaction_type = 'redeem' AND r.created_at >= %s AND r.created_at < %s
                  ) AS money_coupon_clients_used
                """,
                (start_at, end_at, start_at, end_at, start_at, end_at, start_at, end_at),
            )
            coupon_usage = await cur.fetchone()

            # Current lifecycle of the money-coupon cohort issued in this period.
            # Redemption is attributed through coin-lot consumption, not generic coin spend.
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
                  WHERE ws.created_at >= %s AND ws.created_at < %s
                    AND COALESCE(ws.coins_awarded, 0) > 0
                )
                SELECT COUNT(*)::int AS issued_count,
                       COALESCE(SUM(nominal), 0)::bigint AS issued_nominal_rub,
                       COUNT(*) FILTER (WHERE earn_id IS NULL)::int AS untracked_count,
                       COUNT(*) FILTER (WHERE earn_id IS NOT NULL AND spent >= awarded)::int AS fully_used_count,
                       COUNT(*) FILTER (WHERE earn_id IS NOT NULL AND spent > 0 AND spent < awarded
                                          AND expires_at > now())::int AS partially_used_count,
                       COUNT(*) FILTER (WHERE earn_id IS NOT NULL AND spent = 0
                                          AND expires_at > now())::int AS available_count,
                       COUNT(*) FILTER (WHERE earn_id IS NOT NULL AND expires_at <= now()
                                          AND spent < awarded)::int AS expired_count,
                       COALESCE(SUM(spent), 0)::bigint AS redeemed_coins,
                       COALESCE(SUM(GREATEST(awarded - spent, 0))
                         FILTER (WHERE earn_id IS NOT NULL AND expires_at > now()), 0)::bigint
                         AS active_remaining_coins,
                       COALESCE(SUM(GREATEST(awarded - spent, 0))
                         FILTER (WHERE earn_id IS NOT NULL AND expires_at <= now()), 0)::bigint
                         AS expired_remaining_coins
                FROM coupon_lots
                """,
                (start_at, end_at),
            )
            coupon_lifecycle = await cur.fetchone()

            await cur.execute(
                """
                SELECT aps.service_name_snapshot AS name,
                       COUNT(*)::int AS procedure_count,
                       COUNT(DISTINCT a.id)::int AS visits,
                       COALESCE(SUM(aps.price_snapshot_rub),0)::bigint AS listed_value_rub
                FROM appointment_services aps
                JOIN appointments a ON a.id=aps.appointment_id
                WHERE a.status='completed' AND a.starts_at >= %s AND a.starts_at < %s
                GROUP BY aps.service_name_snapshot
                ORDER BY procedure_count DESC, listed_value_rub DESC, name
                LIMIT 8
                """,
                (start_at, end_at),
            )
            services = await cur.fetchall()

            await cur.execute(
                """
                WITH revenue_by_day AS (
                  SELECT date_trunc('day', p.entered_at) AS bucket,
                         SUM(p.actual_amount_rub)::bigint AS revenue_rub
                  FROM payments p
                  WHERE p.entered_at >= %s AND p.entered_at < %s
                  GROUP BY 1
                ),
                expenses_by_day AS (
                  SELECT date_trunc('day', e.expense_date::timestamp) AS bucket,
                         SUM(e.amount_rub)::bigint AS expenses_rub
                  FROM business_expenses e
                  WHERE e.expense_date >= %s AND e.expense_date < %s
                  GROUP BY 1
                )
                SELECT COALESCE(r.bucket, e.bucket) AS bucket,
                       COALESCE(r.revenue_rub, 0)::bigint AS revenue_rub,
                       COALESCE(e.expenses_rub, 0)::bigint AS expenses_rub,
                       (COALESCE(r.revenue_rub, 0) - COALESCE(e.expenses_rub, 0))::bigint
                         AS net_profit_rub
                FROM revenue_by_day r
                FULL OUTER JOIN expenses_by_day e ON e.bucket = r.bucket
                ORDER BY 1
                """,
                (start_at, end_at, start_at.date(), end_at.date()),
            )
            trend = await cur.fetchall()

    return {
        "period": period,
        "from": start_at.isoformat(),
        "to": end_at.isoformat(),
        "metrics": {
            "revenue_rub": revenue["revenue"],
            "expenses_rub": expenses["expenses"],
            "net_profit_rub": net_profit_rub,
            "previous_revenue_rub": previous_revenue_rub,
            "revenue_change_percent": revenue_change_percent,
            "paid_visits": revenue["paid_visits"],
            "average_check_rub": float(revenue["average_check"]),
            "completed_visits": visits["visits"],
            "visiting_clients": visits["visiting_clients"],
            "new_clients": new_clients["new_clients"],
            "returning_clients": returning["returning_clients"],
            "coins_earned": coins["earned"],
            "coins_spent": coins["spent"],
            "coins_applied_to_visits": coins["appointment_spent"],
            "coin_discounted_visits": coins["coin_discounted_visits"],
            **serialize_money_coupon_analytics(coupons),
            **serialize_money_coupon_usage(coupon_usage),
            "money_coupon_fully_used_count": coupon_lifecycle["fully_used_count"],
            "money_coupon_partially_used_count": coupon_lifecycle["partially_used_count"],
            "money_coupon_available_count": coupon_lifecycle["available_count"],
            "money_coupon_expired_count": coupon_lifecycle["expired_count"],
            "money_coupon_untracked_count": coupon_lifecycle["untracked_count"],
            "money_coupon_redeemed_coins_issued_in_period": coupon_lifecycle["redeemed_coins"],
            "money_coupon_active_remaining_issued_in_period": coupon_lifecycle["active_remaining_coins"],
            "money_coupon_expired_remaining_issued_in_period": coupon_lifecycle["expired_remaining_coins"],
            "money_coupon_issued_nominal_rub": coupon_lifecycle["issued_nominal_rub"],
        },
        "popular_services": [serialize_service_analytics(row) for row in services],
        "cashflow_trend": [{
            "label": row["bucket"].isoformat(),
            "revenue_rub": row["revenue_rub"],
            "expenses_rub": row["expenses_rub"],
            "net_profit_rub": row["net_profit_rub"],
        } for row in trend],
    }
