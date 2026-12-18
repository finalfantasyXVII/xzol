
DROP TABLE IF EXISTS logi              CASCADE;
DROP TABLE IF EXISTS zayavka_sostav    CASCADE;
DROP TABLE IF EXISTS zayavki           CASCADE;
DROP TABLE IF EXISTS cho_v_zakaze      CASCADE;
DROP TABLE IF EXISTS zakazi            CASCADE;
DROP TABLE IF EXISTS korzina           CASCADE;
DROP TABLE IF EXISTS opredelenii_tovar CASCADE;
DROP TABLE IF EXISTS tovars            CASCADE;
DROP TABLE IF EXISTS kategori          CASCADE;
DROP TABLE IF EXISTS tiketi            CASCADE;
DROP TABLE IF EXISTS xzol_voprosy      CASCADE;
DROP TABLE IF EXISTS users             CASCADE;

CREATE TABLE users (
    id            SERIAL PRIMARY KEY,
    username      VARCHAR(50)  NOT NULL UNIQUE,
    email         VARCHAR(120) NOT NULL UNIQUE,
    password_hash TEXT         NOT NULL,
    role          VARCHAR(10)  NOT NULL DEFAULT 'user'
                  CHECK (role IN ('user', 'admin')),
    balance       BIGINT       NOT NULL DEFAULT 0 CHECK (balance >= 0),
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE TABLE kategori (
    id   SERIAL PRIMARY KEY,
    name VARCHAR(80) NOT NULL UNIQUE
);

CREATE TABLE tovars (
    id          SERIAL PRIMARY KEY,
    kategori_id INT REFERENCES kategori(id) ON DELETE SET NULL,
    nazvanie    VARCHAR(80)  NOT NULL,
    opisanie    VARCHAR(200) NOT NULL,
    badge       VARCHAR(40),
    konstruktor VARCHAR(12) CHECK (konstruktor IN ('osnova', 'dopolnenie')),
    foto        VARCHAR(300),
    udalen      BOOLEAN NOT NULL DEFAULT false  -- true = товар удалён из каталога (его можно вернуть)
);

CREATE TABLE opredelenii_tovar (
    id       SERIAL PRIMARY KEY,
    tovar_id INT         NOT NULL REFERENCES tovars(id) ON DELETE CASCADE,
    name     VARCHAR(80) NOT NULL,
    metka    VARCHAR(80) NOT NULL,
    price    INT         NOT NULL CHECK (price > 0),
    kolvo    INT         NOT NULL DEFAULT 0 CHECK (kolvo >= 0)
);

CREATE INDEX idx_opred_tovar ON opredelenii_tovar(tovar_id);

CREATE TABLE korzina (
    id                   SERIAL PRIMARY KEY,
    user_id              INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    opredelenii_tovar_id INT NOT NULL REFERENCES opredelenii_tovar(id) ON DELETE CASCADE,
    kolvo                INT NOT NULL CHECK (kolvo > 0),
    UNIQUE (user_id, opredelenii_tovar_id)
);

CREATE TABLE zakazi (
    id          SERIAL PRIMARY KEY,
    user_id     INT    NOT NULL REFERENCES users(id),
    symma_price BIGINT NOT NULL CHECK (symma_price >= 0),
    status      VARCHAR(20) NOT NULL DEFAULT 'oplatili'
                CHECK (status IN ('novyi', 'oplatili', 'vypolnen', 'otmenen')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_zakazi_user ON zakazi(user_id);

CREATE TABLE cho_v_zakaze (
    id                   SERIAL PRIMARY KEY,
    zakaz_id             INT NOT NULL REFERENCES zakazi(id) ON DELETE CASCADE,
    opredelenii_tovar_id INT NOT NULL REFERENCES opredelenii_tovar(id),
    kolvo_na_sklade      INT NOT NULL CHECK (kolvo_na_sklade > 0)
);

CREATE INDEX idx_cho_zakaz ON cho_v_zakaze(zakaz_id);

CREATE TABLE zayavki (
    id          SERIAL PRIMARY KEY,
    user_id     INT    NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tip         VARCHAR(10) NOT NULL CHECK (tip IN ('komplekt', 'proshivka')),
    symma_price BIGINT NOT NULL CHECK (symma_price >= 0),
    strana      VARCHAR(60)  NOT NULL DEFAULT '',
    adres       VARCHAR(200) NOT NULL DEFAULT '',
    telegram    VARCHAR(64)  NOT NULL DEFAULT '',
    discord     VARCHAR(64)  NOT NULL DEFAULT '',
    kommentarii VARCHAR(500) NOT NULL DEFAULT '',
    otvet       TEXT,
    status      VARCHAR(12)  NOT NULL DEFAULT 'novaya'
                CHECK (status IN ('novaya', 'v_rabote', 'gotova', 'otklonena')),
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE INDEX idx_zayavki_user ON zayavki(user_id);

CREATE TABLE zayavka_sostav (
    id                   SERIAL PRIMARY KEY,
    zayavka_id           INT NOT NULL REFERENCES zayavki(id) ON DELETE CASCADE,
    opredelenii_tovar_id INT REFERENCES opredelenii_tovar(id) ON DELETE SET NULL,
    nazvanie             VARCHAR(200) NOT NULL,
    cena                 INT NOT NULL
);

CREATE INDEX idx_zsostav_zayavka ON zayavka_sostav(zayavka_id);

CREATE TABLE tiketi (
    id          SERIAL PRIMARY KEY,
    user_id     INT          NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tema        VARCHAR(100) NOT NULL,
    soobshenie  TEXT         NOT NULL,
    otvet       TEXT,
    status      VARCHAR(10)  NOT NULL DEFAULT 'otkryt'
                CHECK (status IN ('otkryt', 'zakryt')),
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE INDEX idx_tiketi_user ON tiketi(user_id);

-- Журнал действий: входы, заказы, пополнения, заявки, тикеты, изменения товаров и квиза
CREATE TABLE logi (
    id         SERIAL PRIMARY KEY,
    user_id    INT REFERENCES users(id) ON DELETE SET NULL,
    username   VARCHAR(50),
    action     VARCHAR(40)  NOT NULL,
    details    VARCHAR(500) NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE INDEX idx_logi_action ON logi(action);

CREATE TABLE xzol_voprosy (
    id        SERIAL PRIMARY KEY,
    vopros    TEXT         NOT NULL,
    variant1  VARCHAR(120) NOT NULL,
    variant2  VARCHAR(120) NOT NULL,
    pravilnyi SMALLINT     NOT NULL DEFAULT 0 CHECK (pravilnyi IN (0, 1, 2)),
    golosa1   INT          NOT NULL DEFAULT 0 CHECK (golosa1 >= 0),
    golosa2   INT          NOT NULL DEFAULT 0 CHECK (golosa2 >= 0)
);

INSERT INTO users (username, email, password_hash, role, balance) VALUES
    ('admin', 'admin@dma.local',
     '240be518fabd2724ddb6f04eeb1da5967448d7e831c08c8fa822809f74c720a9', 'admin', 100000),
    ('user1', 'user1@dma.local',
     'e606e38b0d8c19b24cf0ee3808183162ea7cd63ff7912dbb22b5e803286b4446', 'user', 30000);

INSERT INTO kategori (name) VALUES
    ('DMA-карты'),
    ('Прошивки'),
    ('Комплектующие');

INSERT INTO tovars (kategori_id, nazvanie, opisanie, badge, konstruktor) VALUES
    (1, 'DMA Basic 35T',      'Базовая DMA-карта 35T для старта',                   NULL,                   'osnova'),
    (1, 'DMA Pro / Captain',    'Продвинутые DMA-карты Captain 75T и Pro 100T',      'Лучшее предложение',   'osnova'),
    (2, 'EAC / ACE',            'Прошивка для EAC / ACE и смежных проектов',          NULL,                   NULL),
    (2, 'VGK / ACE Intel',      'Прошивка под платформы Intel (VGK / ACE)',          NULL,                   NULL),
    (2, 'VGK / ACE AMD',        'Прошивка под платформы AMD (VGK / ACE)',            NULL,                   NULL),
    (2, 'FACEIT / Ultimate AMD','Прошивка FACEIT / Ultimate для систем AMD',         NULL,                   NULL),
    (2, 'FACEIT / Ultimate Intel','Прошивка FACEIT / Ultimate для систем Intel',       NULL,                   NULL),
    (3, 'Фьюзер Dichen V6',     'Фьюзер для вывода изображения со второго ПК',       'Рекомендуем',          'dopolnenie'),
    (3, 'Мини-ПК',              'Компактный второй ПК под радар и софт',             NULL,                   'dopolnenie'),
    (3, 'Кабель 1 м',           'Соединительный кабель длиной 1 м',                  NULL,                   'dopolnenie');

INSERT INTO opredelenii_tovar (tovar_id, name, metka, price, kolvo) VALUES
    (1, 'Basic 35T',          'DMA',           25000,  15),
    (2, 'Captain 75T',        'DMA',           42000,  10),
    (2, 'Pro 100T',           'DMA',           55000,   5),
    (3, 'EAC / ACE',          'EAC / ACE',     15000, 100),
    (4, 'VGK / ACE Intel',    'Intel',         20000, 100),
    (5, 'VGK / ACE AMD',      'AMD',           22000, 100),
	(6, 'FACEIT / Ultimate',  'AMD',           22000, 100),
	(7, 'FACEIT / Ultimate',  'Intel',         22000, 100),
    (8, 'Фьюзер Dichen V6',   'Комплектующее', 10000,  20),
    (9, 'Мини-ПК',            'Комплектующее', 15000,  10),
    (10, 'Кабель 1 м',         'Аксессуар',     1500,  40);

INSERT INTO xzol_voprosy (vopros, variant1, variant2, pravilnyi) VALUES
    ('Что означает DMA?', 'Direct Memory Access', 'Digital Media Adapter', 1),
    ('По какому интерфейсу обычно подключается DMA-карта?', 'PCIe', 'VGA', 1),
    ('Что чаще используется для DMA-плат?', 'FPGA-чип', 'Видеокарта', 1),
    ('Для чего нужен второй ПК в DMA-связке?', 'Для обработки данных, полученных от основного ПК', 'Чтобы охлаждать основной ПК', 1),
    ('Какой интерфейс быстрее?', 'PCIe 3.0 x4', 'PCIe 4.0 x4', 2),
    ('Что такое прошивка (firmware) DMA-карты?', 'Встроенное ПО, которое определяет работу устройства', 'Драйвер видеокарты', 1),
    ('Какой формат у современных SSD в слоте M.2?', 'NVMe', 'IDE', 1),
    ('Что важнее при выборе платы?', 'Стабильность', 'Цена', 0);
