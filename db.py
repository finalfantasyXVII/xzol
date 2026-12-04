import psycopg
from psycopg.rows import dict_row

DB_CONFIG = {
    "host": "localhost",
    "port": 5432,
    "dbname": "dma",
    "user": "postgres",
    "password": "123",
}


def get_db():
    return psycopg.connect(**DB_CONFIG, row_factory=dict_row)