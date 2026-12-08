import hashlib
from types import SimpleNamespace
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from db import get_db

app = FastAPI(title="DMA")


class UserRegister(BaseModel):
    username: str
    email: str
    password: str


def hash_pw(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def get_row(cur):
    # превращает строку из базы в объект, чтобы писать поля через точку: row.price
    row = cur.fetchone()
    return SimpleNamespace(**row) if row else None


@app.post("/register")
def register(data: UserRegister):
    pw_hash = hash_pw(data.password)

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM users WHERE username = %s OR email = %s",
                (data.username, data.email),
            )
            if cur.fetchone():
                raise HTTPException(status_code=400, detail="Такой логин или email уже занят")

            cur.execute(
                """
                INSERT INTO users (username, email, password_hash)
                VALUES (%s, %s, %s)
                RETURNING id, username, email, role, balance
                """,
                (data.username, data.email, pw_hash),
            )
            user = cur.fetchone()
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
                WHERE username = %s AND password_hash = %s
                """,
                (vhod.login, hashed),
            )
            account = sql_cur.fetchone()

    if account is None:
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")

    return {"ok": True, "account": account}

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
                    ot.kolvo
                FROM tovars t
                LEFT JOIN kategori k ON k.id = t.kategori_id
                JOIN opredelenii_tovar ot ON ot.tovar_id = t.id
                ORDER BY t.id, ot.id 
                """
            )
            rows = db_cursor.fetchall()
        return {"items": rows}

class ZakazCreate(BaseModel):
    user_id: int
    opredelenii_tovar_id: int
    kolvo: int


@app.post("/zakaz")
def create_order(order: ZakazCreate):
    if order.kolvo <= 0:
        raise HTTPException(status_code=400, detail="Количество должно быть больше 0")

    with get_db() as conn:
        with conn.cursor() as cur:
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

            cur.execute(
                "SELECT balance FROM users WHERE id = %s FOR UPDATE",
                (order.user_id,),
            )
            user_row = get_row(cur)
            if not user_row:
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            if user_row.balance < total_price:
                raise HTTPException(status_code=400, detail="Недостаточно средств на балансе")

            cur.execute(
                """
                INSERT INTO zakazi (user_id, symma_price, status)
                VALUES (%s, %s, 'oplatili')
                RETURNING id
                """,
                (order.user_id, total_price),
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
                (total_price, order.user_id),
            )
            cur.execute(
                "UPDATE opredelenii_tovar SET kolvo = kolvo - %s WHERE id = %s",
                (order.kolvo, order.opredelenii_tovar_id),
            )

            conn.commit()

    return {"message": "Заказ успешно создан", "order_id": order_id}

class TovarCreate(BaseModel):
    user_id: int
    kategori_id: int | None = None
    nazvanie: str
    opisanie: str
    variant_name: str
    metka: str
    price: int
    kolvo: int

@app.post("/tovars")
def add_tovar(data: TovarCreate):
    if data.price <= 0 or data.kolvo < 0:
        raise HTTPException(status_code=400, detail="Некорректная цена или количество")

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT role FROM users WHERE id = %s", (data.user_id,))
            row = get_row(cur)
            if not row:
                raise HTTPException(status_code=404, detail="Пользователь не найден")
            if row.role != "admin":
                raise HTTPException(status_code=403, detail="Только для админа")

            cur.execute(
                """
                INSERT INTO tovars (kategori_id, nazvanie, opisanie)
                VALUES (%s, %s, %s)
                RETURNING id
                """,
                (data.kategori_id, data.nazvanie, data.opisanie),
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
            conn.commit()

    return {"ok": True, "tovar_id": tovar_id, "variant_id": variant_id}

class TovarEdit(BaseModel):
    user_id: int
    nazvanie: str
    opisanie: str
    price: int
    kolvo: int


@app.put("/tovars/{tovar_id}")
def edit_tovar(tovar_id: int, data: TovarEdit):
    if data.price <= 0 or data.kolvo < 0:
        raise HTTPException(status_code=400, detail="Некорректная цена или количество")

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT role FROM users WHERE id = %s", (data.user_id,))
            user = get_row(cur)
            if not user:
                raise HTTPException(status_code=404, detail="Пользователь не найден")
            if user.role != "admin":
                raise HTTPException(status_code=403, detail="Только для админа")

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

            cur.execute(
                """
                UPDATE opredelenii_tovar
                SET price = %s, kolvo = %s
                WHERE tovar_id = %s
                RETURNING id, tovar_id, name, metka, price, kolvo
                """,
                (data.price, data.kolvo, tovar_id),
            )
            variant = cur.fetchone()

            conn.commit()

    return {"message": "Товар обновлён", "tovar": tovar, "variant": variant}

@app.delete("/tovars/{tovar_id}")
def remove_tovar(tovar_id: int, user_id: int):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT role FROM users WHERE id = %s", (user_id,))
            user = get_row(cur)
            if not user:
                raise HTTPException(status_code=404, detail="Пользователь не найден")
            if user.role != "admin":
                raise HTTPException(status_code=403, detail="Только для админа")

            cur.execute("SELECT id FROM tovars WHERE id = %s", (tovar_id,))
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Товар не найден")

            cur.execute(
                """
                SELECT cz.id FROM cho_v_zakaze cz
                JOIN opredelenii_tovar ot ON ot.id = cz.opredelenii_tovar_id
                WHERE ot.tovar_id = %s
                """,
                (tovar_id,),
            )
            if cur.fetchone():
                raise HTTPException(status_code=400, detail="Нельзя удалить: этот товар уже есть в заказах")

            cur.execute("DELETE FROM opredelenii_tovar WHERE tovar_id = %s", (tovar_id,))
            cur.execute("DELETE FROM tovars WHERE id = %s", (tovar_id,))

            conn.commit()

    return {"message": "Товар удалён", "tovar_id": tovar_id}

class Poziciya(BaseModel):
    variant_id: int
    kolvo: int


korzina: dict[int, list[Poziciya]] = {}


class KorzinaItem(BaseModel):
    user_id: int
    variant_id: int
    kolvo: int


@app.post("/korzina/dobavit")
def dobavit_v_korzinu(data: KorzinaItem):
    if data.kolvo <= 0:
        raise HTTPException(status_code=400, detail="Количество должно быть больше 0")

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE id = %s", (data.user_id,))
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            cur.execute(
                "SELECT id, kolvo FROM opredelenii_tovar WHERE id = %s",
                (data.variant_id,),
            )
            variant = get_row(cur)
            if not variant:
                raise HTTPException(status_code=404, detail="Вариант товара не найден")
            v_korzine = sum(
                i.kolvo for i in korzina.get(data.user_id, []) if i.variant_id == data.variant_id
            )
            if variant.kolvo < data.kolvo + v_korzine:
                raise HTTPException(status_code=400, detail="Недостаточно товара на складе")

    spisok = korzina.setdefault(data.user_id, [])
    for item in spisok:
        if item.variant_id == data.variant_id:
            item.kolvo += data.kolvo
            return {"message": "Количество обновлено", "korzina": spisok}

    spisok.append(Poziciya(variant_id=data.variant_id, kolvo=data.kolvo))
    return {"message": "Добавлено в корзину", "korzina": spisok}

@app.get("/korzina/{user_id}")
def smotret_korzinu(user_id: int):
    tovary_v_korzine = []
    itogo = 0

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE id = %s", (user_id,))
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            for item in korzina.get(user_id, []):
                cur.execute(
                    """
                    SELECT ot.id AS variant_id, t.nazvanie,
                           ot.name AS variant_name, ot.price
                    FROM opredelenii_tovar ot
                    JOIN tovars t ON t.id = ot.tovar_id
                    WHERE ot.id = %s
                    """,
                    (item.variant_id,),
                )
                row = get_row(cur)
                if row:
                    summa_pozicii = row.price * item.kolvo
                    itogo += summa_pozicii
                    tovary_v_korzine.append(
                        {
                            "variant_id": row.variant_id,
                            "nazvanie": row.nazvanie,
                            "variant_name": row.variant_name,
                            "price": row.price,
                            "kolvo": item.kolvo,
                            "summa": summa_pozicii,
                        }
                    )

    return {"items": tovary_v_korzine, "itogo": itogo}

class KorzinaKupit(BaseModel):
    user_id: int


@app.post("/korzina/kupit")
def kupit_iz_korziny(data: KorzinaKupit):
    items = korzina.get(data.user_id, [])
    if not items:
        raise HTTPException(status_code=400, detail="Корзина пуста")

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT balance FROM users WHERE id = %s FOR UPDATE", (data.user_id,))
            user = get_row(cur)
            if not user:
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            cur.execute("INSERT INTO zakazi (user_id, symma_price, status) VALUES (%s, 0, 'oplatili') RETURNING id", (data.user_id,))
            zakaz_id = get_row(cur).id
            itogo = 0

            for item in items:
                cur.execute("SELECT price, kolvo FROM opredelenii_tovar WHERE id = %s FOR UPDATE", (item.variant_id,))
                tovar = get_row(cur)
                if not tovar or tovar.kolvo < item.kolvo:
                    raise HTTPException(status_code=400, detail="Недостаточно товара")

                summa = tovar.price * item.kolvo
                itogo += summa

                cur.execute("UPDATE opredelenii_tovar SET kolvo = kolvo - %s WHERE id = %s", (item.kolvo, item.variant_id))
                cur.execute(
                    "INSERT INTO cho_v_zakaze (zakaz_id, opredelenii_tovar_id, kolvo_na_sklade) VALUES (%s, %s, %s)",
                    (zakaz_id, item.variant_id, item.kolvo),
                )

            if user.balance < itogo:
                raise HTTPException(status_code=400, detail="Не хватает денег")

            cur.execute("UPDATE users SET balance = balance - %s WHERE id = %s", (itogo, data.user_id))
            cur.execute("UPDATE zakazi SET symma_price = %s WHERE id = %s", (itogo, zakaz_id))
            conn.commit()

    korzina[data.user_id] = []
    return {"zakaz_id": zakaz_id, "itogo": itogo}

@app.get("/kabinet/{user_id}")
def moi_pokupki(user_id: int):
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
