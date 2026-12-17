-- =====================================================================
--  Миграция для УЖЕ созданной базы dma (данные сохраняются).
--  Можно запускать повторно:  psql -U postgres -d dma -f migration.sql
-- =====================================================================

-- Плашки на товарах и роль товара в конструкторе
ALTER TABLE tovars ADD COLUMN IF NOT EXISTS badge VARCHAR(40);
ALTER TABLE tovars ADD COLUMN IF NOT EXISTS konstruktor VARCHAR(12)
    CHECK (konstruktor IN ('osnova', 'dopolnenie'));

-- Фото карточки товара
ALTER TABLE tovars ADD COLUMN IF NOT EXISTS foto VARCHAR(300);

-- Заявки
CREATE TABLE IF NOT EXISTS zayavki (
    id          SERIAL PRIMARY KEY,
    user_id     INT    NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tip         VARCHAR(10) NOT NULL CHECK (tip IN ('komplekt', 'proshivka')),
    symma_price BIGINT NOT NULL CHECK (symma_price >= 0),
    strana      VARCHAR(60)  NOT NULL DEFAULT '',
    adres       VARCHAR(200) NOT NULL DEFAULT '',
    telegram    VARCHAR(64)  NOT NULL DEFAULT '',
    discord     VARCHAR(64)  NOT NULL DEFAULT '',
    kommentarii VARCHAR(500) NOT NULL DEFAULT '',
    status      VARCHAR(12)  NOT NULL DEFAULT 'novaya'
                CHECK (status IN ('novaya', 'v_rabote', 'gotova', 'otklonena')),
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_zayavki_user ON zayavki(user_id);

-- Ответ администратора на заявку (если таблица zayavki уже была создана раньше)
ALTER TABLE zayavki ADD COLUMN IF NOT EXISTS otvet TEXT;

CREATE TABLE IF NOT EXISTS zayavka_sostav (
    id                   SERIAL PRIMARY KEY,
    zayavka_id           INT NOT NULL REFERENCES zayavki(id) ON DELETE CASCADE,
    opredelenii_tovar_id INT REFERENCES opredelenii_tovar(id) ON DELETE SET NULL,
    nazvanie             VARCHAR(200) NOT NULL,
    cena                 INT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_zsostav_zayavka ON zayavka_sostav(zayavka_id);

-- Чтобы конструктор на сайте заработал, укажи роли товаров, например:
--   UPDATE tovars SET konstruktor = 'osnova'     WHERE kategori_id = 1;  -- DMA-карты
--   UPDATE tovars SET konstruktor = 'dopolnenie' WHERE kategori_id = 3;  -- допы
-- или задай роль при добавлении товара в админке на сайте.
