from types import SimpleNamespace
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from db import get_db

router = APIRouter(prefix="/xzol", tags=["xzol"])


class Otvet(BaseModel):
    vopros_id: int
    vybor: Literal[0, 1, 2]


@router.get("/voprosy")
def voprosy_xzol():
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
            if data.vybor == 0:
                cur.execute(
                    "SELECT pravilnyi, golosa1, golosa2 FROM xzol_voprosy WHERE id = %s",
                    (data.vopros_id,),
                )
                row = cur.fetchone()
            else:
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
                if row:
                    conn.commit()

            if not row:
                raise HTTPException(status_code=404, detail="Вопрос не найден")

    row = SimpleNamespace(**row)
    vsego = row.golosa1 + row.golosa2
    procent1 = round(row.golosa1 * 100 / vsego) if vsego else 0
    procent2 = 100 - procent1 if vsego else 0

    return {
        "pravilnyi": row.pravilnyi,
        "pravilno": data.vybor == row.pravilnyi,
        "procent1": procent1,
        "procent2": procent2,
    }