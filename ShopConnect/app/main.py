
"""ShopConnect HTTP API and static frontend."""

from __future__ import annotations

import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from app import ai, db, woo

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

logger = logging.getLogger("shopconnect")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    mode = "demo" if not woo.is_configured() else "woocommerce"
    logger.info("ShopConnect database ready (%s)", mode)
    yield


app = FastAPI(
    title="ShopConnect",
    summary="A small CRM for customers, orders, and WooCommerce follow-up.",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=200)
    phone: str = Field(default="", max_length=40)
    address: str = Field(default="", max_length=300)

    @field_validator("name", "email", "phone", "address", mode="before")
    @classmethod
    def strip_text(cls, value: object) -> str:
        if value is None:
            return ""
        return str(value).strip()

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        if " " in value or "@" not in value:
            raise ValueError("Enter an email address")

        local, _, domain = value.partition("@")

        if (
            not local
            or "." not in domain
            or domain.startswith(".")
            or domain.endswith(".")
        ):
            raise ValueError("Enter an email address")

        return value


class StatusIn(BaseModel):
    status: str

    @field_validator("status")
    @classmethod
    def check_status(cls, value: str) -> str:
        cleaned = value.strip().lower()

        if cleaned not in ai.STATUSES:
            allowed = ", ".join(ai.STATUSES)
            raise ValueError(f"Status must be one of: {allowed}")

        return cleaned


class FollowUpIn(BaseModel):
    order_id: int


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/health")
def health():
    return {"ok": True, "app": "ShopConnect"}


@app.get("/api/meta")
def meta():
    return {
        "statuses": ai.STATUSES,
        "currency": os_currency(),
        "integration": integration_info(),
        "ai": ai.service_status(),
    }


@app.get("/api/stats")
def get_stats():
    payload = db.stats()
    payload["recent_orders"] = db.list_orders(limit=6)
    payload["pending_orders"] = db.list_orders(
        status="pending",
        oldest=True,
        limit=5,
    )
    return payload


@app.get("/api/customers")
def get_customers(q: str = ""):
    return {"customers": db.list_customers(q)}


@app.get("/api/customers/{customer_id}")
def get_customer(customer_id: int):
    customer = db.get_customer(customer_id)

    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")

    return customer


@app.post("/api/customers", status_code=201)
def post_customer(payload: CustomerIn):
    return db.create_customer(payload.model_dump())


@app.put("/api/customers/{customer_id}")
def put_customer(customer_id: int, payload: CustomerIn):
    customer = db.update_customer(customer_id, payload.model_dump())

    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")

    return customer


@app.delete("/api/customers/{customer_id}")
def remove_customer(customer_id: int):
    result = db.delete_customer(customer_id)

    if result == "missing":
        raise HTTPException(status_code=404, detail="Customer not found")

    if result == "has_orders":
        raise HTTPException(
            status_code=409,
            detail="This customer still has orders, so the record was kept.",
        )

    return {"ok": True}


@app.get("/api/orders")
def get_orders(status: str = "", q: str = ""):
    cleaned = status.strip().lower()

    if cleaned and cleaned not in ai.STATUSES:
        raise HTTPException(
            status_code=422,
            detail="Unknown order status filter",
        )

    return {"orders": db.list_orders(status=cleaned, query=q)}


@app.patch("/api/orders/{order_id}/status")
def patch_order_status(order_id: int, payload: StatusIn):
    order = db.get_order(order_id)

    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")

    remote = "not_linked"

    if order["external_id"]:
        if woo.is_configured():
            try:
                woo.push_status(order["external_id"], payload.status)

            except woo.WooCommerceError as exc:
                raise HTTPException(
                    status_code=502,
                    detail=(
                        "The status was kept unchanged. "
                        f"WooCommerce update failed: {exc}"
                    ),
                ) from exc

            remote = "updated"

        else:
            remote = "skipped_no_credentials"

    updated = db.set_order_status(order_id, payload.status)

    messages = {
        "updated": "Order status updated in ShopConnect and WooCommerce.",
        "not_linked": "Order status updated in ShopConnect.",
        "skipped_no_credentials": (
            "Order status updated in ShopConnect. "
            "WooCommerce was not updated because credentials "
            "are not configured."
        ),
    }

    return {
        "ok": True,
        "woocommerce": remote,
        "message": messages[remote],
        "order": updated,
    }


@app.get("/api/follow-ups")
def get_follow_ups():
    orders = db.list_orders(
        status="pending",
        oldest=True,
        limit=50,
    )

    return {
        "orders": [
            {**order, "draft": ai.template_message(order)}
            for order in orders
        ]
    }


@app.post("/api/ai/follow-up")
def post_follow_up(payload: FollowUpIn):
    order = db.get_order(payload.order_id)

    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")

    if order["status"] != "pending":
        raise HTTPException(
            status_code=409,
            detail="Follow-up drafts are prepared for pending orders.",
        )

    result = ai.draft_follow_up(order)
    result["order_id"] = order["id"]

    return result


# ---------------------------------------------------------
# NEW: Extract customer information from WooCommerce orders
# ---------------------------------------------------------

def extract_customers_from_orders(orders: list[dict]) -> list[dict]:
    customers = {}

    for order in orders:
        email = str(order.get("email") or "").strip().lower()
        customer_id = str(
            order.get("customer_external_id") or ""
        ).strip()

        if not email:
            continue

        # Use WooCommerce customer ID where available.
        # For guest orders, use the email to identify the customer.
        external_id = customer_id or f"guest-{email}"

        if external_id not in customers:
            customers[external_id] = {
                "external_id": external_id,
                "name": order.get("name") or "Customer",
                "email": email,
                "phone": order.get("phone") or "",
                "address": order.get("address") or "",
            }

    return list(customers.values())


# ---------------------------------------------------------
# UPDATED: WooCommerce synchronization
# ---------------------------------------------------------

@app.post("/api/sync")
def sync_woocommerce():

    if not woo.is_configured():
        raise HTTPException(
            status_code=400,
            detail=(
                "WooCommerce credentials are not set. "
                "ShopConnect is running in demo mode."
            ),
        )

    try:
        # Fetch orders directly instead of requesting customers.
        orders = woo.fetch_orders()

        # Extract customer details from those orders.
        customers = extract_customers_from_orders(orders)

        # Import both into the ShopConnect database.
        counts = db.import_records(customers, orders)

    except woo.WooCommerceError as exc:
        logger.exception("WooCommerce synchronization failed")

        raise HTTPException(
            status_code=502,
            detail=str(exc),
        ) from exc

    except Exception as exc:
        logger.exception("ShopConnect import failed")

        raise HTTPException(
            status_code=500,
            detail=f"ShopConnect import failed: {exc}",
        ) from exc

    summary = {
        "ok": True,
        "customers": counts["customers"],
        "orders": counts["orders"],
        "at": datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ),
        "message": (
            f"Imported {count_phrase(counts['customers'], 'customer')} "
            f"and {count_phrase(counts['orders'], 'order')} "
            "from WooCommerce orders."
        ),
    }

    db.set_meta("last_sync", json.dumps(summary))

    return summary


@app.post("/api/demo/reset")
def reset_demo():
    db.reset_demo()
    totals = db.stats()

    return {
        "ok": True,
        "message": "Sample customers and orders are loaded in the local database.",
        "customers": totals["customers"],
        "orders": totals["orders"],
    }


def integration_info() -> dict:
    configured = woo.is_configured()
    raw_sync = db.get_meta("last_sync")

    last_sync = None

    if raw_sync:
        try:
            last_sync = json.loads(raw_sync)
        except json.JSONDecodeError:
            last_sync = None

    return {
        "demo_mode": not configured,
        "woocommerce_configured": configured,
        "store_host": woo.store_host() if configured else "",
        "last_sync": last_sync,
    }


def count_phrase(count: int, singular: str) -> str:
    noun = singular if count == 1 else f"{singular}s"
    return f"{count} {noun}"


def os_currency() -> str:
    value = (
        os.environ.get("SHOPCONNECT_CURRENCY", "USD")
        .strip()
        .upper()
        or "USD"
    )

    if len(value) != 3 or not value.isalpha():
        return "USD"

    return value
