from types import SimpleNamespace
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from db import get_db
from logi import log_action
from pyJWT import get_current_user_id

router = APIRouter(prefix="/xzol", tags=["xzol"])


def admin_only(user_id: int = Depends(get_current_user_id)) -> int:
    """Пускает только пользователей с role = 'admin'."""
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT role FROM users WHERE id = %s", (user_id,))
            row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="Пользователь не найден, войдите заново")
    if row["role"] != "admin":
        raise HTTPException(status_code=403, detail="Только для админа")
    return user_id


# ---------------------------------------------------------------------
# Игра
# ---------------------------------------------------------------------
class Otvet(BaseModel):
    vopros_id: int
    vybor: Literal[1, 2]


@router.get("/voprosy")
def voprosy_xzol():
    # правильный ответ клиенту не отправляем
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, vopros, variant1, variant2 FROM xzol_voprosy ORDER BY random() LIMIT 10"
            )
            voprosy = cur.fetchall()
    return {"voprosy": voprosy}


@router.post("/otvet")
def otvet_xzol(data: Otvet):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE xzol_voprosy
                SET golosa1 = golosa1 + CASE WHEN %s = 1 THEN 1 ELSE 0 END,
                    golosa2 = golosa2 + CASE WHEN %s = 2 THEN 1 ELSE 0 END
                WHERE id = %s
                RETURNING pravilnyi, golosa1, golosa2
                """,
                (data.vybor, data.vybor, data.vopros_id),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Вопрос не найден")
            conn.commit()

    row = SimpleNamespace(**row)
    vsego = row.golosa1 + row.golosa2
    procent1 = round(row.golosa1 * 100 / vsego) if vsego else 0
    procent2 = 100 - procent1 if vsego else 0

    return {
        "pravilnyi": row.pravilnyi,  # 0 — вопрос-опрос, правильного ответа нет
        "pravilno": data.vybor == row.pravilnyi,
        "procent1": procent1,
        "procent2": procent2,
    }


# ---------------------------------------------------------------------
# Админка вопросов
# ---------------------------------------------------------------------
class VoprosCreate(BaseModel):
    vopros: str = Field(min_length=1, max_length=300)
    variant1: str = Field(min_length=1, max_length=120)
    variant2: str = Field(min_length=1, max_length=120)
    pravilnyi: Literal[0, 1, 2] = 0


@router.get("/admin/voprosy")
def spisok_voprosov(admin_id: int = Depends(admin_only)):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, vopros, variant1, variant2, pravilnyi, golosa1, golosa2
                FROM xzol_voprosy
                ORDER BY id DESC
                """
            )
            rows = cur.fetchall()
    return {"voprosy": rows}


@router.post("/admin/voprosy")
def dobavit_vopros(data: VoprosCreate, admin_id: int = Depends(admin_only)):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO xzol_voprosy (vopros, variant1, variant2, pravilnyi)
                VALUES (%s, %s, %s, %s)
                RETURNING id
                """,
                (data.vopros.strip(), data.variant1.strip(), data.variant2.strip(), data.pravilnyi),
            )
            new_id = cur.fetchone()["id"]
            log_action(cur, admin_id, "vopros_dobavlen", f"Вопрос квиза №{new_id}: {data.vopros.strip()[:80]}")
            conn.commit()
    return {"message": "Вопрос добавлен", "id": new_id}


@router.delete("/admin/voprosy/{vopros_id}")
def udalit_vopros(vopros_id: int, admin_id: int = Depends(admin_only)):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM xzol_voprosy WHERE id = %s RETURNING id", (vopros_id,))
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Вопрос не найден")
            log_action(cur, admin_id, "vopros_udalen", f"Вопрос квиза №{vopros_id} удалён")
            conn.commit()
    return {"message": "Вопрос удалён", "id": vopros_id}
