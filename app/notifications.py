import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import Bot

from app.config import settings

logger = logging.getLogger(__name__)
MOSCOW = ZoneInfo("Europe/Moscow")


def _format_time(value: datetime) -> str:
    return value.astimezone(MOSCOW).strftime("%d.%m.%Y в %H:%M (МСК)")


async def _send(telegram_id: int, message: str) -> None:
    if not settings.telegram_bot_token:
        logger.warning("Telegram notification skipped: bot token is not configured")
        return
    bot = Bot(token=settings.telegram_bot_token)
    try:
        await bot.send_message(chat_id=telegram_id, text=message)
    except Exception:
        logger.exception("Could not send Telegram notification to %s", telegram_id)
    finally:
        await bot.session.close()


async def notify_admins_new_appointment(*, appointment_id: int, starts_at: datetime, client_name: str, username: str | None, services: list[str], note: str) -> None:
    contact = f"@{username}" if username else "username не указан"
    message = (
        "🗓 Новая запись ANDREEVA HAIR LAB\n"
        f"Запись №{appointment_id}\nКлиент: {client_name or 'Клиент'} ({contact})\n"
        f"Время: {_format_time(starts_at)}\nУслуги: {', '.join(services)}"
        + (f"\nКомментарий: {note}" if note else "")
    )
    for admin_id in settings.admin_ids:
        await _send(admin_id, message)


async def notify_client_appointment_status(*, telegram_id: int, appointment_id: int, starts_at: datetime, status: str, admin_note: str = "") -> None:
    messages = {
        "confirmed": "✅ Ваша запись подтверждена.",
        "completed": "💜 Спасибо за посещение ANDREEVA HAIR LAB!",
        "cancelled": "Запись отменена. Если хотите выбрать другое время, откройте приложение.",
        "no_show": "По записи отмечено отсутствие. Если это ошибка, свяжитесь с мастером.",
    }
    message = (
        f"{messages.get(status, 'Статус вашей записи изменён.')}\n"
        f"Запись №{appointment_id}\nВремя: {_format_time(starts_at)}"
        + (f"\nКомментарий мастера: {admin_note}" if admin_note else "")
    )
    await _send(telegram_id, message)


async def notify_client_appointment_rescheduled(*, telegram_id: int, appointment_id: int, old_starts_at: datetime, new_starts_at: datetime) -> None:
    message = (
        "🔄 Ваша запись ANDREEVA HAIR LAB перенесена.\n"
        f"Запись №{appointment_id}\nБыло: {_format_time(old_starts_at)}\n"
        f"Новое время: {_format_time(new_starts_at)}"
    )
    await _send(telegram_id, message)
