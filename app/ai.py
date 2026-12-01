"""Draft follow-up messages for pending orders.

An OpenAI-compatible chat API is used when OPENAI_API_KEY is set.
Otherwise the built-in writer produces the draft on this computer.
"""

from __future__ import annotations

import os
from datetime import datetime

import httpx

STATUSES = [
    "pending",
    "processing",
    "on-hold",
    "completed",
    "cancelled",
    "refunded",
    "failed",
]


def service_status() -> dict:
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
    return {
        "mode": "openai" if key else "template",
        "model": model if key else "",
    }


def draft_follow_up(order: dict) -> dict:
    """Return a message, the writer that produced it, and an optional notice."""
    fallback = template_message(order)
    if service_status()["mode"] != "openai":
        return {"message": fallback, "source": "template", "notice": ""}
    try:
        message = _openai_message(order)
    except Exception:
        return {
            "message": fallback,
            "source": "template",
            "notice": "The AI service did not respond, so ShopConnect used the built-in draft.",
        }
    cleaned = (message or "").strip()
    if not cleaned:
        return {
            "message": fallback,
            "source": "template",
            "notice": "The AI service returned an empty draft, so ShopConnect used the built-in draft.",
        }
    return {"message": cleaned[:2000], "source": "openai", "notice": ""}


def template_message(order: dict) -> str:
    full_name = (order.get("customer_name") or "").strip()
    first_name = full_name.split()[0] if full_name else "there"
    item = (order.get("summary") or "").strip() or "your recent purchase"
    total = _money(order.get("total"))
    when = _pretty_date(order.get("order_date") or "")
    number = order.get("number") or order.get("id")
    return (
        f"Subject: Checking in on order #{number}\n\n"
        f"Hi {first_name},\n\n"
        f"Thank you for shopping with us. Order #{number} from {when} "
        f"({item}, total {total}) is still pending, and I wanted to make sure "
        f"nothing got stuck at checkout.\n\n"
        f"Reply to this note if you would like help finishing the order, or if a "
        f"payment has already gone through. We are happy to confirm it and move "
        f"the order along.\n\n"
        f"Warm regards,\n"
        f"ShopConnect Customer Care"
    )


def _openai_message(order: dict) -> str:
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
    base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/")
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    facts = (
        f"Customer name: {order.get('customer_name', '')}\n"
        f"Customer email: {order.get('customer_email', '')}\n"
        f"Order number: {order.get('number', '')}\n"
        f"Order date: {order.get('order_date', '')}\n"
        f"Order total: {_money(order.get('total'))}\n"
        f"Items: {order.get('summary') or 'Not listed'}\n"
        f"Status: pending\n"
    )
    payload = {
        "model": model,
        "temperature": 0.4,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You draft short customer follow-up messages for a small shop CRM. "
                    "Use only the facts provided. Do not invent tracking numbers, refunds, "
                    "discounts, or payment details. Write plain text with a subject line "
                    "on the first line. Keep it under 130 words."
                ),
            },
            {
                "role": "user",
                "content": "Write a polite follow-up for this pending order.\n\n" + facts,
            },
        ],
    }
    with httpx.Client(timeout=20.0) as client:
        response = client.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json=payload,
        )
    response.raise_for_status()
    body = response.json()
    return body["choices"][0]["message"]["content"]


def _money(value: object) -> str:
    try:
        amount = float(value)
    except (TypeError, ValueError):
        amount = 0.0
    return f"${amount:,.2f}"


def _pretty_date(value: str) -> str:
    try:
        parsed = datetime.strptime(value[:10], "%Y-%m-%d")
    except (TypeError, ValueError):
        return value or "the order date"
    return f"{parsed.strftime('%B')} {parsed.day}, {parsed.year}"
