from datetime import datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query

from app.auth import require_telegram_user
from app.config import settings
from app.database import get_connection

router = APIRouter(prefix="/api/admin/analytics", tags=["admin-analytics"])
BUSINESS_TZ = ZoneInfo("Europe/Moscow")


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

            bucket = "hour" if period == "day" else "day"
            await cur.execute(
                """
                SELECT date_trunc(%s, p.entered_at) AS bucket,
                       SUM(p.actual_amount_rub)::bigint AS revenue
                FROM payments p
                WHERE p.entered_at >= %s AND p.entered_at < %s
                GROUP BY 1 ORDER BY 1
                """,
                (bucket, start_at, end_at),
            )
            trend = await cur.fetchall()

    return {
        "period": period,
        "from": start_at.isoformat(),
        "to": end_at.isoformat(),
        "metrics": {
            "revenue_rub": revenue["revenue"],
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
        },
        "popular_services": [serialize_service_analytics(row) for row in services],
        "revenue_trend": [{
            "label": row["bucket"].isoformat(),
            "revenue_rub": row["revenue"],
        } for row in trend],
    }
