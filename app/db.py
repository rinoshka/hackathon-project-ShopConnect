"""SQLite storage for customers, orders, and small app settings."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "shopconnect.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY,
    external_id TEXT UNIQUE,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    phone TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    external_id TEXT UNIQUE,
    customer_id INTEGER NOT NULL,
    order_date TEXT NOT NULL,
    total REAL NOT NULL,
    status TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (customer_id) REFERENCES customers(id)
);

CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id);
"""

ORDER_SELECT = """
SELECT
    o.id,
    o.external_id,
    o.customer_id,
    o.order_date,
    o.total,
    o.status,
    o.summary,
    c.name AS customer_name,
    c.email AS customer_email,
    c.phone AS customer_phone
FROM orders o
JOIN customers c ON c.id = o.customer_id
"""

SAMPLE_CUSTOMERS = [
    (1, "Maya Chen", "maya.chen@example.com", "555-0142", "18 Harbor Street, Portland, OR 97201", "2026-10-02"),
    (2, "Luis Ortega", "luis.ortega@example.com", "555-0177", "904 West Elm, Austin, TX 78702", "2026-10-04"),
    (3, "Priya Nair", "priya.nair@example.com", "555-0119", "42 Maple Court, Columbus, OH 43215", "2026-10-06"),
    (4, "Jonah Blake", "jonah.blake@example.com", "555-0164", "7 Cedar Lane, Madison, WI 53703", "2026-10-09"),
    (5, "Amina Hassan", "amina.hassan@example.com", "555-0190", "220 King Street, Alexandria, VA 22314", "2026-10-12"),
    (6, "Elena Rossi", "elena.rossi@example.com", "555-0133", "15 Oak Avenue, Denver, CO 80203", "2026-10-15"),
    (7, "Chris Dalton", "chris.dalton@example.com", "555-0188", "88 Pine Road, Boise, ID 83702", "2026-10-18"),
    (8, "Sofia Kim", "sofia.kim@example.com", "555-0126", "501 Lakeview Drive, Chicago, IL 60611", "2026-10-21"),
]

SAMPLE_ORDERS = [
    (1001, 1, "2026-11-28", 84.50, "pending", "Stoneware mug set"),
    (1002, 2, "2026-11-20", 126.00, "completed", "Cotton apron"),
    (1003, 3, "2026-11-26", 54.25, "processing", "Hand-thrown bowl"),
    (1004, 4, "2026-11-29", 210.00, "pending", "Oak serving board"),
    (1005, 5, "2026-11-18", 39.99, "cancelled", "Tea sampler"),
    (1006, 6, "2026-11-22", 67.40, "completed", "Linen napkin set"),
    (1007, 7, "2026-11-30", 15.00, "pending", "Beeswax wraps"),
    (1008, 8, "2026-11-15", 142.75, "completed", "Ceramic vase"),
    (1009, 1, "2026-11-25", 28.00, "processing", "Travel tumbler"),
    (1010, 3, "2026-11-10", 96.10, "completed", "Recipe cards"),
]


def db_path() -> Path:
    configured = os.environ.get("SHOPCONNECT_DB", "").strip()
    return Path(configured) if configured else DEFAULT_DB


@contextmanager
def connect():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_db() -> None:
    with connect() as connection:
        connection.executescript(SCHEMA)
        existing = connection.execute(
            "SELECT value FROM app_meta WHERE key = 'initialized'"
        ).fetchone()
        if existing is None:
            _insert_sample(connection)
            connection.execute(
                "INSERT INTO app_meta (key, value) VALUES ('initialized', '1')"
            )


def reset_demo() -> None:
    with connect() as connection:
        connection.execute("DELETE FROM orders")
        connection.execute("DELETE FROM customers")
        connection.execute("DELETE FROM app_meta WHERE key = 'last_sync'")
        _insert_sample(connection)
        connection.execute(
            "INSERT INTO app_meta (key, value) VALUES ('initialized', '1') "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
        )


def _insert_sample(connection: sqlite3.Connection) -> None:
    connection.executemany(
        """
        INSERT INTO customers (id, external_id, name, email, phone, address, created_at)
        VALUES (?, NULL, ?, ?, ?, ?, ?)
        """,
        SAMPLE_CUSTOMERS,
    )
    connection.executemany(
        """
        INSERT INTO orders (id, external_id, customer_id, order_date, total, status, summary)
        VALUES (?, NULL, ?, ?, ?, ?, ?)
        """,
        SAMPLE_ORDERS,
    )


def get_meta(key: str) -> str | None:
    with connect() as connection:
        row = connection.execute(
            "SELECT value FROM app_meta WHERE key = ?", (key,)
        ).fetchone()
    return None if row is None else row["value"]


def set_meta(key: str, value: str) -> None:
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO app_meta (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def customer_to_dict(row: sqlite3.Row, order_count: int | None = None) -> dict:
    payload = {
        "id": row["id"],
        "external_id": row["external_id"],
        "name": row["name"],
        "email": row["email"],
        "phone": row["phone"],
        "address": row["address"],
        "created_at": row["created_at"],
        "source": "woocommerce" if row["external_id"] else "local",
    }
    if order_count is not None:
        payload["order_count"] = order_count
    return payload


def order_to_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "number": str(row["external_id"] or row["id"]),
        "external_id": row["external_id"],
        "customer_id": row["customer_id"],
        "customer_name": row["customer_name"],
        "customer_email": row["customer_email"],
        "customer_phone": row["customer_phone"],
        "order_date": row["order_date"],
        "total": row["total"],
        "status": row["status"],
        "summary": row["summary"],
        "source": "woocommerce" if row["external_id"] else "local",
    }


def list_customers(query: str = "") -> list[dict]:
    term = query.strip()[:100]
    sql = """
        SELECT c.*, (
            SELECT COUNT(*) FROM orders o WHERE o.customer_id = c.id
        ) AS order_count
        FROM customers c
    """
    params: list[str] = []
    if term:
        pattern = _like(term)
        sql += """
            WHERE c.name LIKE ? ESCAPE '\\'
               OR c.email LIKE ? ESCAPE '\\'
               OR c.phone LIKE ? ESCAPE '\\'
               OR c.address LIKE ? ESCAPE '\\'
        """
        params = [pattern, pattern, pattern, pattern]
    sql += " ORDER BY c.name COLLATE NOCASE"
    with connect() as connection:
        rows = connection.execute(sql, params).fetchall()
    return [customer_to_dict(row, row["order_count"]) for row in rows]


def get_customer(customer_id: int) -> dict | None:
    with connect() as connection:
        row = connection.execute(
            """
            SELECT c.*, (
                SELECT COUNT(*) FROM orders o WHERE o.customer_id = c.id
            ) AS order_count
            FROM customers c
            WHERE c.id = ?
            """,
            (customer_id,),
        ).fetchone()
        if row is None:
            return None
        orders = connection.execute(
            ORDER_SELECT + " WHERE o.customer_id = ? ORDER BY o.order_date DESC, o.id DESC",
            (customer_id,),
        ).fetchall()
    payload = customer_to_dict(row, row["order_count"])
    payload["orders"] = [order_to_dict(order) for order in orders]
    return payload


def create_customer(data: dict) -> dict:
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with connect() as connection:
        cursor = connection.execute(
            """
            INSERT INTO customers (external_id, name, email, phone, address, created_at)
            VALUES (NULL, ?, ?, ?, ?, ?)
            """,
            (data["name"], data["email"], data.get("phone", ""), data.get("address", ""), created_at),
        )
        customer_id = cursor.lastrowid
    customer = get_customer(customer_id)
    assert customer is not None
    return customer


def update_customer(customer_id: int, data: dict) -> dict | None:
    with connect() as connection:
        existing = connection.execute(
            "SELECT id FROM customers WHERE id = ?", (customer_id,)
        ).fetchone()
        if existing is None:
            return None
        connection.execute(
            """
            UPDATE customers
            SET name = ?, email = ?, phone = ?, address = ?
            WHERE id = ?
            """,
            (data["name"], data["email"], data.get("phone", ""), data.get("address", ""), customer_id),
        )
    return get_customer(customer_id)


def delete_customer(customer_id: int) -> str:
    """Return ok, missing, or has_orders."""
    with connect() as connection:
        row = connection.execute(
            "SELECT id FROM customers WHERE id = ?", (customer_id,)
        ).fetchone()
        if row is None:
            return "missing"
        order_count = connection.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE customer_id = ?", (customer_id,)
        ).fetchone()["n"]
        if order_count:
            return "has_orders"
        connection.execute("DELETE FROM customers WHERE id = ?", (customer_id,))
    return "ok"


def list_orders(status: str = "", query: str = "", oldest: bool = False, limit: int = 200) -> list[dict]:
    clauses = []
    params: list[object] = []
    if status:
        clauses.append("o.status = ?")
        params.append(status)
    term = query.strip()[:100]
    if term:
        pattern = _like(term)
        clauses.append(
            """(
                c.name LIKE ? ESCAPE '\\'
                OR o.summary LIKE ? ESCAPE '\\'
                OR CAST(o.id AS TEXT) LIKE ? ESCAPE '\\'
                OR IFNULL(o.external_id, '') LIKE ? ESCAPE '\\'
            )"""
        )
        params.extend([pattern, pattern, pattern, pattern])
    sql = ORDER_SELECT
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    direction = "ASC" if oldest else "DESC"
    sql += f" ORDER BY o.order_date {direction}, o.id {direction} LIMIT ?"
    params.append(max(1, min(limit, 200)))
    with connect() as connection:
        rows = connection.execute(sql, params).fetchall()
    return [order_to_dict(row) for row in rows]


def get_order(order_id: int) -> dict | None:
    with connect() as connection:
        row = connection.execute(ORDER_SELECT + " WHERE o.id = ?", (order_id,)).fetchone()
    return None if row is None else order_to_dict(row)


def set_order_status(order_id: int, status: str) -> dict | None:
    with connect() as connection:
        existing = connection.execute(
            "SELECT id FROM orders WHERE id = ?", (order_id,)
        ).fetchone()
        if existing is None:
            return None
        connection.execute(
            "UPDATE orders SET status = ? WHERE id = ?", (status, order_id)
        )
    return get_order(order_id)


def stats() -> dict:
    with connect() as connection:
        customers = connection.execute("SELECT COUNT(*) AS n FROM customers").fetchone()["n"]
        orders = connection.execute("SELECT COUNT(*) AS n FROM orders").fetchone()["n"]
        pending = connection.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE status = 'pending'"
        ).fetchone()["n"]
        completed = connection.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE status = 'completed'"
        ).fetchone()["n"]
        grouped = connection.execute(
            "SELECT status, COUNT(*) AS n FROM orders GROUP BY status"
        ).fetchall()
    return {
        "customers": customers,
        "orders": orders,
        "pending": pending,
        "completed": completed,
        "by_status": {row["status"]: row["n"] for row in grouped},
    }


def clean_external_id(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text in {"", "0", "None"}:
        return None
    return text


def import_records(customers: list[dict], orders: list[dict]) -> dict:
    """Insert or update WooCommerce customers and orders. Local-only rows stay."""
    with connect() as connection:
        id_by_external: dict[str, int] = {}
        for customer in customers:
            local_id = _upsert_customer(connection, customer)
            external_id = clean_external_id(customer.get("external_id"))
            if external_id:
                id_by_external[external_id] = local_id
        for order in orders:
            external_order = str(order.get("external_id") or "").strip()
            if not external_order or external_order == "0":
                continue
            order = {**order, "external_id": external_order}
            external_customer = clean_external_id(order.get("customer_external_id"))
            local_customer = id_by_external.get(external_customer) if external_customer else None
            if local_customer is None:
                local_customer = _upsert_customer(
                    connection,
                    {
                        "external_id": external_customer,
                        "name": order.get("name") or "Guest customer",
                        "email": order.get("email") or "",
                        "phone": order.get("phone") or "",
                        "address": order.get("address") or "",
                    },
                )
                if external_customer:
                    id_by_external[external_customer] = local_customer
            _upsert_order(connection, order, local_customer)
    return {"customers": len(customers), "orders": len(orders)}


def _upsert_customer(connection: sqlite3.Connection, customer: dict) -> int:
    external_id = clean_external_id(customer.get("external_id"))
    row = None
    if external_id:
        row = connection.execute(
            "SELECT id FROM customers WHERE external_id = ?", (external_id,)
        ).fetchone()
    email = (customer.get("email") or "").strip()
    name = customer.get("name") or "Customer"
    if row is None and email:
        row = connection.execute(
            "SELECT id FROM customers WHERE email = ? COLLATE NOCASE ORDER BY id LIMIT 1",
            (email,),
        ).fetchone()
    if row is None and not email and not external_id:
        row = connection.execute(
            """
            SELECT id FROM customers
            WHERE external_id IS NULL AND email = '' AND name = ?
            ORDER BY id LIMIT 1
            """,
            (name,),
        ).fetchone()
    phone = customer.get("phone") or ""
    address = customer.get("address") or ""
    if row:
        connection.execute(
            """
            UPDATE customers
            SET external_id = COALESCE(?, external_id),
                name = ?, email = ?, phone = ?, address = ?
            WHERE id = ?
            """,
            (external_id, name, email, phone, address, row["id"]),
        )
        return row["id"]
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cursor = connection.execute(
        """
        INSERT INTO customers (external_id, name, email, phone, address, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (external_id, name, email, phone, address, created_at),
    )
    return int(cursor.lastrowid)


def _upsert_order(connection: sqlite3.Connection, order: dict, customer_id: int) -> int:
    external_id = str(order["external_id"])
    row = connection.execute(
        "SELECT id FROM orders WHERE external_id = ?", (external_id,)
    ).fetchone()
    values = (
        customer_id,
        order["order_date"],
        order["total"],
        order["status"] or "pending",
        order.get("summary") or "",
    )
    if row:
        connection.execute(
            """
            UPDATE orders
            SET customer_id = ?, order_date = ?, total = ?, status = ?, summary = ?
            WHERE id = ?
            """,
            (*values, row["id"]),
        )
        return row["id"]
    cursor = connection.execute(
        """
        INSERT INTO orders (external_id, customer_id, order_date, total, status, summary)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (external_id, *values),
    )
    return int(cursor.lastrowid)
