import os, sqlite3

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
IS_PG = DATABASE_URL.startswith(("postgres://", "postgresql://"))

if IS_PG:
    import psycopg2
    from psycopg2.extras import RealDictCursor

SQLITE_PATH = os.environ.get("SQLITE_PATH", "cotiza_global.db")

def get_conn():
    if IS_PG:
        return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
    conn = sqlite3.connect(SQLITE_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def q(sql):
    return sql.replace("?", "%s") if IS_PG else sql

def init_db():
    conn = get_conn()
    cur = conn.cursor()
    id_pk = "SERIAL PRIMARY KEY" if IS_PG else "INTEGER PRIMARY KEY AUTOINCREMENT"
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS workspaces (
            id {id_pk},
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            default_currency TEXT DEFAULT 'USD',
            tax_label TEXT DEFAULT 'TAX',
            tax_rate_bps INTEGER DEFAULT 0,
            plan TEXT DEFAULT 'free',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS quotes (
            id {id_pk},
            workspace_id INTEGER NOT NULL,
            slug TEXT UNIQUE NOT NULL,
            client_name TEXT NOT NULL,
            client_phone TEXT DEFAULT '',
            currency TEXT DEFAULT 'USD',
            status TEXT DEFAULT 'sent',
            subtotal_minor INTEGER NOT NULL DEFAULT 0,
            tax_minor INTEGER NOT NULL DEFAULT 0,
            total_minor INTEGER NOT NULL DEFAULT 0,
            notes TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS quote_items (
            id {id_pk},
            quote_id INTEGER NOT NULL,
            description TEXT NOT NULL,
            qty INTEGER NOT NULL DEFAULT 1,
            unit_price_minor INTEGER NOT NULL DEFAULT 0
        )
    """)
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS quote_events (
            id {id_pk},
            quote_id INTEGER NOT NULL,
            event_type TEXT NOT NULL,
            detail TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS receipt_hashes (
            id {id_pk},
            workspace_id INTEGER NOT NULL,
            quote_id INTEGER NOT NULL,
            sha256 TEXT UNIQUE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    conn.close()
