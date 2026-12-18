from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import require_telegram_user
from app.config import settings
from app.database import get_connection

router = APIRouter(prefix="/api/admin/wheel", tags=["admin-wheel"])


async def require_admin(auth: dict = Depends(require_telegram_user)) -> dict:
    if auth["telegram_id"] not in settings.admin_ids:
        raise HTTPException(status_code=403, detail="Administrator access required")
    return auth


class PrizeInput(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=1000)
    color: str = Field(default="#8edcff", pattern=r"^#[0-9a-fA-F]{6}$")
    weight: float = Field(default=1, ge=0, le=1_000_000)
    is_active: bool = True
    max_wins: int | None = Field(default=None, ge=0, le=1_000_000)
    sort_order: int = Field(default=0, ge=0, le=10000)


@router.get("/prizes")
async def list_prizes(admin: dict = Depends(require_admin)):
    async with await get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute("""
                SELECT id, title, description, color, weight, is_active,
                       max_wins, wins_count, sort_order
                FROM wheel_prizes ORDER BY sort_order, id
            """)
            rows = await cur.fetchall()
    return {"prizes": [dict(row) for row in rows]}


@router.post("/prizes", status_code=201)
async def create_prize(payload: PrizeInput, admin: dict = Depends(require_admin)):
    async with await get_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("""
                    INSERT INTO wheel_prizes
                      (title, description, color, weight, is_active, max_wins, sort_order)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    RETURNING id, title, description, color, weight, is_active,
                              max_wins, wins_count, sort_order
                """, (payload.title, payload.description, payload.color, payload.weight,
                      payload.is_active, payload.max_wins, payload.sort_order))
                row = await cur.fetchone()
                await cur.execute("""
                    INSERT INTO admin_audit_log (admin_telegram_id, action, entity_type, entity_id, details)
                    VALUES (%s, 'create', 'wheel_prize', %s, jsonb_build_object('title', %s))
                """, (admin["telegram_id"], row["id"], payload.title))
    return {"prize": dict(row)}


@router.put("/prizes/{prize_id}")
async def update_prize(prize_id: int, payload: PrizeInput, admin: dict = Depends(require_admin)):
    async with await get_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("""
                    UPDATE wheel_prizes SET title=%s, description=%s, color=%s, weight=%s,
                      is_active=%s, max_wins=%s, sort_order=%s
                    WHERE id=%s
                    RETURNING id, title, description, color, weight, is_active,
                              max_wins, wins_count, sort_order
                """, (payload.title, payload.description, payload.color, payload.weight,
                      payload.is_active, payload.max_wins, payload.sort_order, prize_id))
                row = await cur.fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="Prize not found")
                await cur.execute("""
                    INSERT INTO admin_audit_log (admin_telegram_id, action, entity_type, entity_id)
                    VALUES (%s, 'update', 'wheel_prize', %s)
                """, (admin["telegram_id"], prize_id))
    return {"prize": dict(row)}


@router.delete("/prizes/{prize_id}")
async def deactivate_prize(prize_id: int, admin: dict = Depends(require_admin)):
    async with await get_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("""
                    UPDATE wheel_prizes SET is_active=FALSE
                    WHERE id=%s RETURNING id
                """, (prize_id,))
                row = await cur.fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="Prize not found")
                await cur.execute("""
                    INSERT INTO admin_audit_log (admin_telegram_id, action, entity_type, entity_id)
                    VALUES (%s, 'deactivate', 'wheel_prize', %s)
                """, (admin["telegram_id"], prize_id))
    return {"ok": True, "prize_id": prize_id}


@router.get("/spins")
async def list_spins(limit: int = 100, admin: dict = Depends(require_admin)):
    if limit < 1 or limit > 500:
        raise HTTPException(status_code=422, detail="Limit must be between 1 and 500")
    async with await get_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute("""
                SELECT ws.id, ws.prize_title_snapshot, ws.created_at,
                       ws.coins_awarded, ws.coins_expire_at,
                       c.telegram_id, c.telegram_username, c.first_name, c.last_name
                FROM wheel_spins ws
                JOIN clients c ON c.id=ws.client_id
                ORDER BY ws.created_at DESC LIMIT %s
            """, (limit,))
            rows = await cur.fetchall()
    return {"spins": [{
        "id": r["id"], "prize": r["prize_title_snapshot"],
        "created_at": r["created_at"].isoformat(),
        "coins_awarded": r["coins_awarded"],
        "coins_expire_at": r["coins_expire_at"].isoformat() if r["coins_expire_at"] else None,
        "client": {"telegram_id": r["telegram_id"], "username": r["telegram_username"],
                   "first_name": r["first_name"], "last_name": r["last_name"]}
    } for r in rows]}
