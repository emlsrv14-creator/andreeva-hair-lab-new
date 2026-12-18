from datetime import datetime, timedelta, timezone

COINS_PER_500_RUB = 25
RUB_PER_COIN = 1
COIN_VALIDITY_MONTHS = 6


def calculate_earned_coins(actual_amount_rub: int) -> int:
    """Calculate coins from the administrator-entered actual payment only."""
    if isinstance(actual_amount_rub, bool) or not isinstance(actual_amount_rub, int):
        raise TypeError("actual_amount_rub must be an integer number of RUB")
    if actual_amount_rub < 0:
        raise ValueError("actual_amount_rub cannot be negative")
    return (actual_amount_rub // 500) * COINS_PER_500_RUB


def coin_expiry_date(earned_at: datetime | None = None) -> datetime:
    """Return expiry timestamp six calendar months after earning."""
    earned_at = earned_at or datetime.now(timezone.utc)
    if earned_at.tzinfo is None:
        earned_at = earned_at.replace(tzinfo=timezone.utc)
    month_index = earned_at.month - 1 + COIN_VALIDITY_MONTHS
    year = earned_at.year + month_index // 12
    month = month_index % 12 + 1
    import calendar
    day = min(earned_at.day, calendar.monthrange(year, month)[1])
    return earned_at.replace(year=year, month=month, day=day)


def format_coin_rule() -> str:
    return f"{COINS_PER_500_RUB} коинов за каждые полные 500 ₽ фактической оплаты; 1 коин = {RUB_PER_COIN} ₽."
