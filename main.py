import hashlib
from types import SimpleNamespace
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field
from db import get_db
from pyJWT import create_access_token, get_current_user_id
from xzol import router as xzol_router
from datetime import date

app = FastAPI(title="DMA vanish")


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
            account = get_row(sql_cur)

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
    opredelenii_tovar_id: int
    kolvo: int


@app.post("/zakaz")
def create_order(order: ZakazCreate, user_id: int = Depends(get_current_user_id)):
    if order.kolvo <= 0:
        raise HTTPException(status_code=400, detail="Количество должно быть больше 0")

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT balance FROM users WHERE id = %s FOR UPDATE",
                (user_id,),
            )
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
    nazvanie: str = Field(min_length=1, max_length=80)
    opisanie: str = Field(min_length=1, max_length=200)
    variant_name: str = Field(min_length=1, max_length=80)
    metka: str = Field(min_length=1, max_length=80)
    price: int = Field(le=1_000_000_000)
    kolvo: int = Field(le=1_000_000_000)

@app.post("/tovars")
def add_tovar(data: TovarCreate, admin_id: int = Depends(get_admin_id)):
    if data.price <= 0 or data.kolvo < 0:
        raise HTTPException(status_code=400, detail="Некорректная цена или количество")

    with get_db() as conn:
        with conn.cursor() as cur:
            if data.kategori_id is not None:
                cur.execute("SELECT id FROM kategori WHERE id = %s", (data.kategori_id,))
                if not cur.fetchone():
                    raise HTTPException(status_code=400, detail="Такой категории нет")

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
    nazvanie: str = Field(min_length=1, max_length=80)
    opisanie: str = Field(min_length=1, max_length=200)
    price: int = Field(le=1_000_000_000)
    kolvo: int = Field(le=1_000_000_000)


@app.put("/tovars/{tovar_id}")
def edit_tovar(tovar_id: int, data: TovarEdit, admin_id: int = Depends(get_admin_id)):
    if data.price <= 0 or data.kolvo < 0:
        raise HTTPException(status_code=400, detail="Некорректная цена или количество")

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
def remove_tovar(tovar_id: int, admin_id: int = Depends(get_admin_id)):
    with get_db() as conn:
        with conn.cursor() as cur:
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

            cur.execute("DELETE FROM opredelenii_tovar WHERE tovar_id = %s RETURNING id", (tovar_id,))
            udalennie = []
            while row := get_row(cur):
                udalennie.append(row.id)
            cur.execute("DELETE FROM tovars WHERE id = %s", (tovar_id,))

            conn.commit()

    for spisok in korzina.values():
        spisok[:] = [item for item in spisok if item.variant_id not in udalennie]

    return {"message": "Товар удалён", "tovar_id": tovar_id}

class Poziciya(BaseModel):
    variant_id: int
    kolvo: int


korzina: dict[int, list[Poziciya]] = {}


class KorzinaItem(BaseModel):
    variant_id: int
    kolvo: int


@app.post("/korzina/dobavit")
def dobavit_v_korzinu(data: KorzinaItem, user_id: int = Depends(get_current_user_id)):
    if data.kolvo <= 0:
        raise HTTPException(status_code=400, detail="Количество должно быть больше 0")

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE id = %s", (user_id,))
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
                i.kolvo for i in korzina.get(user_id, []) if i.variant_id == data.variant_id
            )
            if variant.kolvo < data.kolvo + v_korzine:
                raise HTTPException(status_code=400, detail="Недостаточно товара на складе")

    spisok = korzina.setdefault(user_id, [])
    for item in spisok:
        if item.variant_id == data.variant_id:
            item.kolvo += data.kolvo
            return {"message": "Количество обновлено", "korzina": spisok}

    spisok.append(Poziciya(variant_id=data.variant_id, kolvo=data.kolvo))
    return {"message": "Добавлено в корзину", "korzina": spisok}

@app.get("/korzina")
def smotret_korzinu(user_id: int = Depends(get_current_user_id)):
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

@app.post("/korzina/kupit")
def kupit_iz_korziny(user_id: int = Depends(get_current_user_id)):
    items = korzina.get(user_id, [])
    if not items:
        raise HTTPException(status_code=400, detail="Корзина пуста")

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT balance FROM users WHERE id = %s FOR UPDATE", (user_id,))
            user = get_row(cur)
            if not user:
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            items = korzina.get(user_id, [])
            if not items:
                raise HTTPException(status_code=400, detail="Корзина пуста")

            itogo = 0
            for item in sorted(items, key=lambda i: i.variant_id):
                cur.execute("SELECT price, kolvo FROM opredelenii_tovar WHERE id = %s FOR UPDATE", (item.variant_id,))
                tovar = get_row(cur)
                if not tovar or tovar.kolvo < item.kolvo:
                    raise HTTPException(status_code=400, detail="Недостаточно товара")
                itogo += tovar.price * item.kolvo

            if user.balance < itogo:
                raise HTTPException(status_code=400, detail="Не хватает денег")

            cur.execute(
                "INSERT INTO zakazi (user_id, symma_price, status) VALUES (%s, %s, 'oplatili') RETURNING id",
                (user_id, itogo),
            )
            zakaz_id = get_row(cur).id

            for item in items:
                cur.execute("UPDATE opredelenii_tovar SET kolvo = kolvo - %s WHERE id = %s", (item.kolvo, item.variant_id))
                cur.execute(
                    "INSERT INTO cho_v_zakaze (zakaz_id, opredelenii_tovar_id, kolvo_na_sklade) VALUES (%s, %s, %s)",
                    (zakaz_id, item.variant_id, item.kolvo),
                )

            cur.execute("UPDATE users SET balance = balance - %s WHERE id = %s", (itogo, user_id))
            korzina[user_id] = []
            conn.commit()

    return {"zakaz_id": zakaz_id, "itogo": itogo}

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
                cur.execute("SELECT * FROM tiketi ORDER BY id DESC")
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
    god = 2000 + int(data.srok[3:])
    if mesyac < 1 or mesyac > 12:
        raise HTTPException(status_code=400, detail="Неверный месяц в сроке действия")
    segodnya = date.today()
    if (god, mesyac) < (segodnya.year, segodnya.month):
        raise HTTPException(status_code=400, detail="Срок действия карты истёк")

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
            conn.commit()

    return {"ok": True, "balance": user["balance"]}

