from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import require_telegram_user
from app.config import settings
from app.database import get_connection

public_router = APIRouter(prefix="/api/services", tags=["services"])
admin_router = APIRouter(prefix="/api/admin/services", tags=["admin-services"])


class ServiceInput(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2000)
    duration_minutes: int = Field(gt=0, le=1440)
    price_rub: int = Field(ge=0, le=10_000_000)
    sort_order: int = Field(default=0, ge=0, le=10000)
    is_active: bool = True


async def require_admin(auth: dict = Depends(require_telegram_user)) -> dict:
    if auth["telegram_id"] not in settings.admin_ids:
        raise HTTPException(status_code=403, detail="Administrator access required")
    return auth


@public_router.get("")
async def list_active_services():
    async with await get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT id, name, description, duration_minutes, price_rub
                FROM services WHERE is_active = TRUE ORDER BY sort_order, id
                """
            )
            rows = await cur.fetchall()
    return {"services": [dict(row) for row in rows]}


@admin_router.get("")
async def list_all_services(admin: dict = Depends(require_admin)):
    async with await get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT id, name, description, duration_minutes, price_rub, is_active, sort_order
                FROM services ORDER BY sort_order, id
                """
            )
            rows = await cur.fetchall()
    return {"services": [dict(row) for row in rows]}


@admin_router.post("", status_code=201)
async def create_service(payload: ServiceInput, admin: dict = Depends(require_admin)):
    async with await get_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO services (name, description, duration_minutes, price_rub, is_active, sort_order)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING id, name, description, duration_minutes, price_rub, is_active, sort_order
                    """,
                    (payload.name, payload.description, payload.duration_minutes,
                     payload.price_rub, payload.is_active, payload.sort_order),
                )
                row = await cur.fetchone()
                await cur.execute(
                    """
                    INSERT INTO admin_audit_log (admin_telegram_id, action, entity_type, entity_id)
                    VALUES (%s, 'create', 'service', %s)
                    """,
                    (admin["telegram_id"], row["id"]),
                )
    return {"service": dict(row)}


@admin_router.put("/{service_id}")
async def update_service(service_id: int, payload: ServiceInput, admin: dict = Depends(require_admin)):
    async with await get_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    UPDATE services SET name=%s, description=%s, duration_minutes=%s,
                        price_rub=%s, is_active=%s, sort_order=%s
                    WHERE id=%s
                    RETURNING id, name, description, duration_minutes, price_rub, is_active, sort_order
                    """,
                    (payload.name, payload.description, payload.duration_minutes,
                     payload.price_rub, payload.is_active, payload.sort_order, service_id),
                )
                row = await cur.fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="Service not found")
                await cur.execute(
                    """
                    INSERT INTO admin_audit_log (admin_telegram_id, action, entity_type, entity_id)
                    VALUES (%s, 'update', 'service', %s)
                    """,
                    (admin["telegram_id"], service_id),
                )
    return {"service": dict(row)}


@admin_router.delete("/{service_id}")
async def deactivate_service(service_id: int, admin: dict = Depends(require_admin)):
    async with await get_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    "UPDATE services SET is_active=FALSE WHERE id=%s RETURNING id",
                    (service_id,),
                )
                row = await cur.fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="Service not found")
                await cur.execute(
                    """
                    INSERT INTO admin_audit_log (admin_telegram_id, action, entity_type, entity_id)
                    VALUES (%s, 'deactivate', 'service', %s)
                    """,
                    (admin["telegram_id"], service_id),
                )
    return {"ok": True, "service_id": service_id}
