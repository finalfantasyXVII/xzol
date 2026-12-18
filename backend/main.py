import hashlib
from types import SimpleNamespace
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from db import get_db
from logi import log_action
from pyJWT import create_access_token, get_current_user_id
from xzol import router as xzol_router

app = FastAPI(title="DMA vanish")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class UserRegister(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    email: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1)


def hash_pw(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def get_row(cur):
    row = cur.fetchone()
    return SimpleNamespace(**row) if row else None


def get_admin_id(user_id: int = Depends(get_current_user_id)) -> int:
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT role FROM users WHERE id = %s", (user_id,))
            user = get_row(cur)

    if not user:
        raise HTTPException(status_code=401, detail="Пользователь не найден, войдите заново")
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Только для админа")
    return user_id


@app.post("/register")
def register(data: UserRegister):
    pw_hash = hash_pw(data.password)

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (username, email, password_hash)
                VALUES (%s, %s, %s)
                ON CONFLICT DO NOTHING
                RETURNING id, username, email, role, balance
                """,
                (data.username, data.email, pw_hash),
            )
            user = cur.fetchone()
            if not user:
                raise HTTPException(status_code=400, detail="Такой логин или email уже занят")
            log_action(cur, user["id"], "registratsiya", f"Новый аккаунт {user['username']}")
            conn.commit()

    return {"message": "Аккаунт создан", "user": user}


class UserLogin(BaseModel):
    login: str
    password: str


@app.post("/login")
def zahod(vhod: UserLogin):
    hashed = hash_pw(vhod.password)

    with get_db() as db_conn:
        with db_conn.cursor() as sql_cur:
            sql_cur.execute(
                """
                SELECT id, username, email, role, balance
                FROM users
                WHERE (username = %s OR email = %s) AND password_hash = %s
                """,
                (vhod.login, vhod.login, hashed),
            )
            account = get_row(sql_cur)
            if account:
                log_action(sql_cur, account.id, "vhod", f"Вход в аккаунт {account.username}")
            else:
                log_action(sql_cur, None, "vhod_oshibka", f"Неудачная попытка входа: {vhod.login[:60]}")

    if account is None:
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")

    return {
        "ok": True,
        "access_token": create_access_token(account.id),
        "token_type": "bearer",
        "account": {
            "id": account.id,
            "username": account.username,
            "email": account.email,
            "role": account.role,
            "balance": account.balance,
        },  
    }

@app.post("/logout")
def vyhoda(user_id: int = Depends(get_current_user_id)):
    return {"ok": True, "message": "Выход выполнен", "user_id": user_id}

@app.get("/me")
def kto_ya(user_id: int = Depends(get_current_user_id)):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, username, email, role, balance FROM users WHERE id = %s", (user_id,))
            user = cur.fetchone()
    if not user:
        raise HTTPException(status_code=401, detail="Пользователь не найден, войдите заново")
    return user


@app.get("/tovars")
def load_catalog():
    with get_db() as conn:
        with conn.cursor() as db_cursor:
            db_cursor.execute(
                """
                SELECT
                    t.id AS tovar_id,
                    t.nazvanie,
                    t.opisanie,
                    k.name AS kategori_name,
                    ot.id AS variant_id,
                    ot.name AS variant_name,
                    ot.metka,
                    ot.price,
                    ot.kolvo,
                    t.badge,
                    t.konstruktor,
                    t.foto
                FROM tovars t
                LEFT JOIN kategori k ON k.id = t.kategori_id
                JOIN opredelenii_tovar ot ON ot.tovar_id = t.id
                WHERE t.udalen = false
                ORDER BY t.id, ot.id
                """
            )
            rows = db_cursor.fetchall()
    return {"items": rows}


class ZakazCreate(BaseModel):
    opredelenii_tovar_id: int
    kolvo: int = Field(gt=0)


@app.post("/zakaz")
def create_order(order: ZakazCreate, user_id: int = Depends(get_current_user_id)):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT balance FROM users WHERE id = %s FOR UPDATE", (user_id,))
            user_row = get_row(cur)
            if not user_row:
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            cur.execute(
                "SELECT kolvo, price FROM opredelenii_tovar WHERE id = %s FOR UPDATE",
                (order.opredelenii_tovar_id,),
            )
            tovar_var = get_row(cur)
            if not tovar_var:
                raise HTTPException(status_code=404, detail="Товар не найден")

            if order.kolvo > tovar_var.kolvo:
                raise HTTPException(status_code=400, detail="Недостаточно товара на складе")

            total_price = tovar_var.price * order.kolvo
            if user_row.balance < total_price:
                raise HTTPException(status_code=400, detail="Недостаточно средств на балансе")

            cur.execute(
                """
                INSERT INTO zakazi (user_id, symma_price, status)
                VALUES (%s, %s, 'oplatili')
                RETURNING id
                """,
                (user_id, total_price),
            )
            order_id = get_row(cur).id

            cur.execute(
                """
                INSERT INTO cho_v_zakaze (zakaz_id, opredelenii_tovar_id, kolvo_na_sklade)
                VALUES (%s, %s, %s)
                """,
                (order_id, order.opredelenii_tovar_id, order.kolvo),
            )

            cur.execute(
                "UPDATE users SET balance = balance - %s WHERE id = %s",
                (total_price, user_id),
            )
            cur.execute(
                "UPDATE opredelenii_tovar SET kolvo = kolvo - %s WHERE id = %s",
                (order.kolvo, order.opredelenii_tovar_id),
            )

            conn.commit()

    return {"message": "Заказ успешно создан", "order_id": order_id}


class TovarCreate(BaseModel):
    kategori_id: int | None = None
    badge: str | None = Field(default=None, max_length=40)
    konstruktor: Literal["osnova", "dopolnenie"] | None = None
    foto: str | None = Field(default=None, max_length=300)  # путь или ссылка на фото, например img/card.jpg
    nazvanie: str = Field(min_length=1, max_length=80)
    opisanie: str = Field(min_length=1, max_length=200)
    variant_name: str = Field(min_length=1, max_length=80)
    metka: str = Field(min_length=1, max_length=80)
    price: int = Field(gt=0, le=1_000_000_000)
    kolvo: int = Field(ge=0, le=1_000_000_000)


@app.post("/tovars")
def add_tovar(data: TovarCreate, admin_id: int = Depends(get_admin_id)):
    with get_db() as conn:
        with conn.cursor() as cur:
            if data.kategori_id is not None:
                cur.execute("SELECT id FROM kategori WHERE id = %s", (data.kategori_id,))
                if not cur.fetchone():
                    raise HTTPException(status_code=400, detail="Такой категории нет")

            cur.execute(
                """
                INSERT INTO tovars (kategori_id, nazvanie, opisanie, badge, konstruktor, foto)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    data.kategori_id, data.nazvanie, data.opisanie,
                    (data.badge or "").strip() or None, data.konstruktor, (data.foto or "").strip() or None,
                ),
            )
            tovar_id = get_row(cur).id

            cur.execute(
                """
                INSERT INTO opredelenii_tovar (tovar_id, name, metka, price, kolvo)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id
                """,
                (tovar_id, data.variant_name, data.metka, data.price, data.kolvo),
            )
            variant_id = get_row(cur).id
            log_action(cur, admin_id, "tovar_dobavlen", f"{data.nazvanie} / {data.variant_name}, {data.price} VC")
            conn.commit()

    return {"ok": True, "tovar_id": tovar_id, "variant_id": variant_id}


class TovarEdit(BaseModel):
    variant_id: int | None = None
    nazvanie: str = Field(min_length=1, max_length=80)
    opisanie: str = Field(min_length=1, max_length=200)
    price: int = Field(gt=0, le=1_000_000_000)
    kolvo: int = Field(ge=0, le=1_000_000_000)


@app.put("/tovars/{tovar_id}")
def edit_tovar(tovar_id: int, data: TovarEdit, admin_id: int = Depends(get_admin_id)):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE tovars
                SET nazvanie = %s, opisanie = %s
                WHERE id = %s
                RETURNING id, kategori_id, nazvanie, opisanie
                """,
                (data.nazvanie, data.opisanie, tovar_id),
            )
            tovar = cur.fetchone()
            if not tovar:
                raise HTTPException(status_code=404, detail="Товар не найден")

            if data.variant_id is not None:
                cur.execute(
                    """
                    UPDATE opredelenii_tovar
                    SET price = %s, kolvo = %s
                    WHERE id = %s AND tovar_id = %s
                    RETURNING id, tovar_id, name, metka, price, kolvo
                    """,
                    (data.price, data.kolvo, data.variant_id, tovar_id),
                )
                updated_variant = cur.fetchone()
                if not updated_variant:
                    raise HTTPException(status_code=404, detail="Вариант товара не найден")
                variants = [updated_variant]
            else:
                cur.execute(
                    """
                    UPDATE opredelenii_tovar
                    SET price = %s, kolvo = %s
                    WHERE tovar_id = %s
                    RETURNING id, tovar_id, name, metka, price, kolvo
                    """,
                    (data.price, data.kolvo, tovar_id),
                )
                variants = cur.fetchall()

            log_action(cur, admin_id, "tovar_izmenen", f"Товар №{tovar_id}: {data.nazvanie}")
            conn.commit()

    return {"message": "Товар обновлён", "tovar": tovar, "variants": variants}


@app.delete("/tovars/{tovar_id}")
def remove_tovar(tovar_id: int, admin_id: int = Depends(get_admin_id)):
    # товар не стирается из базы, а помечается удалённым: его можно сразу вернуть
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE tovars SET udalen = true WHERE id = %s AND udalen = false RETURNING id, nazvanie",
                (tovar_id,),
            )
            tovar = get_row(cur)
            if not tovar:
                raise HTTPException(status_code=404, detail="Товар не найден")

            # из корзин удалённый товар убираем, чтобы его нельзя было купить
            cur.execute(
                """
                DELETE FROM korzina
                WHERE opredelenii_tovar_id IN (SELECT id FROM opredelenii_tovar WHERE tovar_id = %s)
                """,
                (tovar_id,),
            )
            log_action(cur, admin_id, "tovar_udalen", f"Товар №{tovar_id} «{tovar.nazvanie}» удалён (можно вернуть)")
            conn.commit()

    return {"message": "Товар удалён", "tovar_id": tovar_id, "mozhno_vernut": True}


@app.get("/tovars/udalennye")
def udalennye_tovary(admin_id: int = Depends(get_admin_id)):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    t.id AS tovar_id,
                    t.nazvanie,
                    t.opisanie,
                    k.name AS kategori_name,
                    ot.id AS variant_id,
                    ot.name AS variant_name,
                    ot.price,
                    ot.kolvo
                FROM tovars t
                LEFT JOIN kategori k ON k.id = t.kategori_id
                JOIN opredelenii_tovar ot ON ot.tovar_id = t.id
                WHERE t.udalen = true
                ORDER BY t.id, ot.id
                """
            )
            rows = cur.fetchall()
    return {"items": rows}


@app.post("/tovars/{tovar_id}/vosstanovit")
def vosstanovit_tovar(tovar_id: int, admin_id: int = Depends(get_admin_id)):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE tovars SET udalen = false WHERE id = %s AND udalen = true RETURNING id, nazvanie",
                (tovar_id,),
            )
            tovar = get_row(cur)
            if not tovar:
                raise HTTPException(status_code=404, detail="Удалённый товар не найден")
            log_action(cur, admin_id, "tovar_vosstanovlen", f"Товар №{tovar_id} «{tovar.nazvanie}» возвращён в каталог")
            conn.commit()

    return {"message": "Товар возвращён", "tovar_id": tovar_id}


class KorzinaItem(BaseModel):
    variant_id: int
    kolvo: int = Field(gt=0)


@app.post("/korzina/dobavit")
def dobavit_v_korzinu(data: KorzinaItem, user_id: int = Depends(get_current_user_id)):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE id = %s", (user_id,))
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            cur.execute(
                """
                SELECT ot.id, ot.kolvo
                FROM opredelenii_tovar ot
                JOIN tovars t ON t.id = ot.tovar_id
                WHERE ot.id = %s AND t.udalen = false
                """,
                (data.variant_id,),
            )
            variant = get_row(cur)
            if not variant:
                raise HTTPException(status_code=404, detail="Вариант товара не найден")

            cur.execute(
                """
                SELECT kolvo AS v_korzine
                FROM korzina
                WHERE user_id = %s AND opredelenii_tovar_id = %s
                """,
                (user_id, data.variant_id),
            )
            existing = get_row(cur)
            v_korzine = existing.v_korzine if existing else 0

            if variant.kolvo < data.kolvo + v_korzine:
                raise HTTPException(status_code=400, detail="Недостаточно товара на складе")

            cur.execute(
                """
                INSERT INTO korzina (user_id, opredelenii_tovar_id, kolvo)
                VALUES (%s, %s, %s)
                ON CONFLICT (user_id, opredelenii_tovar_id)
                DO UPDATE SET kolvo = korzina.kolvo + EXCLUDED.kolvo
                RETURNING id, opredelenii_tovar_id AS variant_id, kolvo
                """,
                (user_id, data.variant_id, data.kolvo),
            )
            saved = cur.fetchone()
            conn.commit()

    return {"message": "Корзина обновлена", "item": saved}


@app.delete("/korzina/{variant_id}")
def udalit_iz_korziny(variant_id: int, user_id: int = Depends(get_current_user_id)):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM korzina
                WHERE user_id = %s AND opredelenii_tovar_id = %s
                RETURNING id
                """,
                (user_id, variant_id),
            )
            deleted = cur.fetchone()
            if not deleted:
                raise HTTPException(status_code=404, detail="Позиция в корзине не найдена")
            conn.commit()

    return {"message": "Позиция удалена из корзины", "variant_id": variant_id}


@app.get("/korzina")
def smotret_korzinu(user_id: int = Depends(get_current_user_id)):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE id = %s", (user_id,))
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            cur.execute(
                """
                SELECT
                    ot.id AS variant_id,
                    t.nazvanie,
                    ot.name AS variant_name,
                    ot.price,
                    k.kolvo,
                    (ot.price * k.kolvo) AS summa
                FROM korzina k
                JOIN opredelenii_tovar ot ON ot.id = k.opredelenii_tovar_id
                JOIN tovars t ON t.id = ot.tovar_id
                WHERE k.user_id = %s
                ORDER BY k.id
                """,
                (user_id,),
            )
            rows = cur.fetchall()

    itogo = sum(r["summa"] for r in rows)
    return {"items": rows, "itogo": itogo}


@app.post("/korzina/kupit")
def kupit_iz_korziny(user_id: int = Depends(get_current_user_id)):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT balance FROM users WHERE id = %s FOR UPDATE", (user_id,))
            user = get_row(cur)
            if not user:
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            cur.execute(
                """
                SELECT k.opredelenii_tovar_id AS variant_id, k.kolvo
                FROM korzina k
                WHERE k.user_id = %s
                ORDER BY k.opredelenii_tovar_id
                """,
                (user_id,),
            )
            items = cur.fetchall()
            if not items:
                raise HTTPException(status_code=400, detail="Корзина пуста")

            itogo = 0
            for item in items:
                cur.execute(
                    "SELECT price, kolvo FROM opredelenii_tovar WHERE id = %s FOR UPDATE",
                    (item["variant_id"],),
                )
                tovar = get_row(cur)
                if not tovar or tovar.kolvo < item["kolvo"]:
                    raise HTTPException(status_code=400, detail="Недостаточно товара")
                itogo += tovar.price * item["kolvo"]

            if user.balance < itogo:
                raise HTTPException(status_code=400, detail="Не хватает денег")

            cur.execute(
                """
                INSERT INTO zakazi (user_id, symma_price, status)
                VALUES (%s, %s, 'oplatili')
                RETURNING id
                """,
                (user_id, itogo),
            )
            zakaz_id = get_row(cur).id

            for item in items:
                cur.execute(
                    "UPDATE opredelenii_tovar SET kolvo = kolvo - %s WHERE id = %s",
                    (item["kolvo"], item["variant_id"]),
                )
                cur.execute(
                    """
                    INSERT INTO cho_v_zakaze (zakaz_id, opredelenii_tovar_id, kolvo_na_sklade)
                    VALUES (%s, %s, %s)
                    """,
                    (zakaz_id, item["variant_id"], item["kolvo"]),
                )

            cur.execute(
                "UPDATE users SET balance = balance - %s WHERE id = %s",
                (itogo, user_id),
            )
            cur.execute("DELETE FROM korzina WHERE user_id = %s", (user_id,))
            log_action(cur, user_id, "zakaz", f"Заказ №{zakaz_id} на {itogo} VC")
            conn.commit()

    return {"zakaz_id": zakaz_id, "itogo": itogo, "balance": user.balance - itogo}


@app.get("/kabinet")
def moi_pokupki(user_id: int = Depends(get_current_user_id)):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, username, balance FROM users WHERE id = %s", (user_id,))
            user = cur.fetchone()
            if not user:
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            cur.execute(
                """
                SELECT
                    z.id AS zakaz_id,
                    t.nazvanie,
                    ot.name AS variant,
                    cz.kolvo_na_sklade AS kolvo,
                    ot.price,
                    (cz.kolvo_na_sklade * ot.price) AS summa
                FROM zakazi z
                JOIN cho_v_zakaze cz ON cz.zakaz_id = z.id
                JOIN opredelenii_tovar ot ON ot.id = cz.opredelenii_tovar_id
                JOIN tovars t ON t.id = ot.tovar_id
                WHERE z.user_id = %s
                ORDER BY z.id DESC
                """,
                (user_id,),
            )
            pokupki = cur.fetchall()

    return {
        "user": user,
        "pokupki": pokupki,
    }


class TiketCreate(BaseModel):
    tema: str
    soobshenie: str


class TiketOtvet(BaseModel):
    otvet: str


@app.post("/tiketi")
def sozdat_tiket(data: TiketCreate, user_id: int = Depends(get_current_user_id)):
    if not data.tema.strip() or not data.soobshenie.strip():
        raise HTTPException(status_code=400, detail="Заполните тему и сообщение")
    if len(data.tema) > 100:
        raise HTTPException(status_code=400, detail="Тема длиннее 100 символов")

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE id = %s", (user_id,))
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            cur.execute(
                "INSERT INTO tiketi (user_id, tema, soobshenie) VALUES (%s, %s, %s) RETURNING id",
                (user_id, data.tema, data.soobshenie),
            )
            tiket_id = get_row(cur).id
            log_action(cur, user_id, "tiket_sozdan", f"Тикет №{tiket_id}: {data.tema[:80]}")
            conn.commit()

    return {"message": "Тикет создан", "tiket_id": tiket_id}


@app.get("/tiketi")
def moi_tiketi(user_id: int = Depends(get_current_user_id)):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT role FROM users WHERE id = %s", (user_id,))
            user = get_row(cur)
            if not user:
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            if user.role == "admin":
                cur.execute(
                    "SELECT t.*, u.username FROM tiketi t JOIN users u ON u.id = t.user_id ORDER BY t.id DESC"
                )
            else:
                cur.execute("SELECT * FROM tiketi WHERE user_id = %s ORDER BY id DESC", (user_id,))
            tiketi = cur.fetchall()

    return {"tiketi": tiketi}


@app.post("/tiketi/{tiket_id}/otvet")
def otvetit_na_tiket(tiket_id: int, data: TiketOtvet, admin_id: int = Depends(get_admin_id)):
    if not data.otvet.strip():
        raise HTTPException(status_code=400, detail="Ответ пустой")

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE tiketi SET otvet = %s, status = 'zakryt' WHERE id = %s RETURNING *",
                (data.otvet, tiket_id),
            )
            tiket = cur.fetchone()
            if not tiket:
                raise HTTPException(status_code=404, detail="Тикет не найден")
            log_action(cur, admin_id, "tiket_otvet", f"Ответ на тикет №{tiket_id}, тикет закрыт")
            conn.commit()

    return {"message": "Ответ отправлен", "tiket": tiket}


app.include_router(xzol_router, dependencies=[Depends(get_current_user_id)])


class Oplata(BaseModel):
    nomer_karty: str = Field(min_length=16, max_length=16)
    srok: str = Field(pattern=r"^\d{2}/\d{2}$")
    cvv: str = Field(pattern=r"^\d{3}$")
    summa: int = Field(gt=0, le=100000)


@app.post("/oplata/popolnit")
def popolnit_balans(data: Oplata, user_id: int = Depends(get_current_user_id)):
    if not data.nomer_karty.isdigit():
        raise HTTPException(status_code=400, detail="Номер карты должен состоять из цифр")

    mesyac = int(data.srok[:2])
    if mesyac < 1 or mesyac > 12:
        raise HTTPException(status_code=400, detail="Неверный месяц в сроке действия")

    if data.nomer_karty == "1488148814881488":
        raise HTTPException(status_code=402, detail="Карта отклонена банком")

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE users SET balance = balance + %s WHERE id = %s RETURNING balance",
                (data.summa, user_id),
            )
            user = cur.fetchone()
            if not user:
                raise HTTPException(status_code=401, detail="Пользователь не найден")
            log_action(cur, user_id, "popolnenie", f"Пополнение на {data.summa} VC, баланс {user['balance']} VC")
            conn.commit()

    return {"ok": True, "balance": user["balance"]}


# ---------------------------------------------------------------------
# Категории, конструктор комплекта, заявки, статистика
# ---------------------------------------------------------------------
@app.get("/kategorii")
def spisok_kategorii():
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, name FROM kategori ORDER BY id")
            rows = cur.fetchall()
    return {"items": rows}


@app.get("/konstruktor")
def konstruktor():
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    t.konstruktor,
                    t.id AS tovar_id,
                    t.nazvanie,
                    t.opisanie,
                    t.badge,
                    ot.id AS variant_id,
                    ot.name AS variant_name,
                    ot.metka,
                    ot.price,
                    ot.kolvo
                FROM tovars t
                JOIN opredelenii_tovar ot ON ot.tovar_id = t.id
                WHERE t.konstruktor IS NOT NULL AND t.udalen = false
                ORDER BY t.id, ot.id
                """
            )
            rows = cur.fetchall()
    return {
        "osnova": [r for r in rows if r["konstruktor"] == "osnova"],
        "dopolnenie": [r for r in rows if r["konstruktor"] == "dopolnenie"],
    }


@app.get("/stats")
def statistika():
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    (SELECT COALESCE(SUM(kolvo_na_sklade), 0) FROM cho_v_zakaze)::int AS prodano,
                    (SELECT COUNT(*) FROM zakazi)::int AS zakazov,
                    (SELECT COUNT(*) FROM users)::int AS klientov,
                    (SELECT COUNT(*) FROM zayavki)::int AS zayavok
                """
            )
            row = cur.fetchone()
    return row


class ZayavkaCreate(BaseModel):
    tip: Literal["komplekt", "proshivka"]
    items: list[int] = Field(min_length=1, max_length=20)
    strana: str = Field(default="", max_length=60)
    adres: str = Field(default="", max_length=200)
    telegram: str = Field(default="", max_length=64)
    discord: str = Field(default="", max_length=64)
    kommentarii: str = Field(default="", max_length=500)


class ZayavkaStatus(BaseModel):
    status: Literal["novaya", "v_rabote", "gotova", "otklonena"]
    otvet: str | None = Field(default=None, max_length=1000)  # ответ пользователю (необязательно)


@app.post("/zayavki")
def sozdat_zayavku(data: ZayavkaCreate, user_id: int = Depends(get_current_user_id)):
    telegram = data.telegram.strip()
    discord = data.discord.strip()
    if not telegram and not discord:
        raise HTTPException(status_code=400, detail="Укажите Telegram или Discord для связи")
    if data.tip == "komplekt" and (not data.strana.strip() or not data.adres.strip()):
        raise HTTPException(status_code=400, detail="Укажите страну и адрес доставки")

    ids = list(dict.fromkeys(data.items))

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE id = %s", (user_id,))
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            cur.execute(
                """
                SELECT ot.id, ot.price, t.konstruktor, t.nazvanie || ' — ' || ot.name AS nazvanie
                FROM opredelenii_tovar ot
                JOIN tovars t ON t.id = ot.tovar_id
                WHERE ot.id = ANY(%s) AND t.udalen = false
                """,
                (ids,),
            )
            rows = cur.fetchall()
            if len(rows) != len(ids):
                raise HTTPException(status_code=404, detail="Товар не найден")

            if data.tip == "komplekt":
                if any(r["konstruktor"] is None for r in rows):
                    raise HTTPException(status_code=400, detail="Эта позиция недоступна в конструкторе")
                if len([r for r in rows if r["konstruktor"] == "osnova"]) != 1:
                    raise HTTPException(status_code=400, detail="Выберите одну DMA-карту в качестве основы")

            itogo = sum(r["price"] for r in rows)

            cur.execute(
                """
                INSERT INTO zayavki (user_id, tip, symma_price, strana, adres, telegram, discord, kommentarii)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    user_id, data.tip, itogo, data.strana.strip(), data.adres.strip(),
                    telegram, discord, data.kommentarii.strip(),
                ),
            )
            zayavka_id = get_row(cur).id

            for r in rows:
                cur.execute(
                    """
                    INSERT INTO zayavka_sostav (zayavka_id, opredelenii_tovar_id, nazvanie, cena)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (zayavka_id, r["id"], r["nazvanie"], r["price"]),
                )
            log_action(cur, user_id, "zayavka", f"Заявка №{zayavka_id} ({data.tip}) на {itogo} VC")
            conn.commit()

    return {"message": "Заявка отправлена", "zayavka_id": zayavka_id, "itogo": itogo}


@app.get("/zayavki")
def moi_zayavki(user_id: int = Depends(get_current_user_id)):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT role FROM users WHERE id = %s", (user_id,))
            user = get_row(cur)
            if not user:
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            query = """
                SELECT
                    z.id, z.tip, z.symma_price, z.status, z.strana, z.adres,
                    z.telegram, z.discord, z.kommentarii, z.otvet, z.created_at, u.username,
                    (
                        SELECT string_agg(zs.nazvanie, ', ' ORDER BY zs.id)
                        FROM zayavka_sostav zs
                        WHERE zs.zayavka_id = z.id
                    ) AS sostav
                FROM zayavki z
                JOIN users u ON u.id = z.user_id
            """
            if user.role == "admin":
                cur.execute(query + " ORDER BY z.id DESC")
            else:
                cur.execute(query + " WHERE z.user_id = %s ORDER BY z.id DESC", (user_id,))
            zayavki = cur.fetchall()

    return {"zayavki": zayavki}


@app.put("/zayavki/{zayavka_id}/status")
def smenit_status_zayavki(zayavka_id: int, data: ZayavkaStatus, admin_id: int = Depends(get_admin_id)):
    with get_db() as conn:
        with conn.cursor() as cur:
            if data.otvet is None:
                cur.execute(
                    "UPDATE zayavki SET status = %s WHERE id = %s RETURNING id, status, otvet",
                    (data.status, zayavka_id),
                )
            else:
                cur.execute(
                    "UPDATE zayavki SET status = %s, otvet = %s WHERE id = %s RETURNING id, status, otvet",
                    (data.status, data.otvet.strip() or None, zayavka_id),
                )
            zayavka = cur.fetchone()
            if not zayavka:
                raise HTTPException(status_code=404, detail="Заявка не найдена")
            otvet_text = " с ответом" if data.otvet and data.otvet.strip() else ""
            log_action(cur, admin_id, "zayavka_status", f"Заявка №{zayavka_id} → {data.status}{otvet_text}")
            conn.commit()

    return {"message": "Статус обновлён", "zayavka": zayavka}


# ---------------------------------------------------------------------
# Журнал действий (логи) — только для админа
# ---------------------------------------------------------------------
@app.get("/logi")
def spisok_logov(action: str = "", limit: int = 300, admin_id: int = Depends(get_admin_id)):
    limit = max(1, min(limit, 1000))
    prefix = "".join(ch for ch in action.lower() if ch.isalpha() or ch == "_")[:30]

    with get_db() as conn:
        with conn.cursor() as cur:
            if prefix:
                cur.execute(
                    """
                    SELECT id, user_id, username, action, details, created_at
                    FROM logi
                    WHERE action LIKE %s
                    ORDER BY id DESC
                    LIMIT %s
                    """,
                    (prefix + "%", limit),
                )
            else:
                cur.execute(
                    "SELECT id, user_id, username, action, details, created_at FROM logi ORDER BY id DESC LIMIT %s",
                    (limit,),
                )
            rows = cur.fetchall()

    return {"logi": rows}
