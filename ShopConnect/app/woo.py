
"""WooCommerce REST client for ShopConnect."""

from __future__ import annotations

import os
from urllib.parse import urlsplit, urlunsplit

import httpx

MAX_PAGES = 5
PAGE_SIZE = 100


class WooCommerceError(Exception):
    """The store could not be read or updated."""


def credentials() -> tuple[str, str, str]:
    return (
        os.environ.get("WOO_STORE_URL", "").strip(),
        os.environ.get("WOO_CONSUMER_KEY", "").strip(),
        os.environ.get("WOO_CONSUMER_SECRET", "").strip(),
    )


def is_configured() -> bool:
    url, key, secret = credentials()
    return bool(url and key and secret)


def store_base(url: str) -> str:
    cleaned = url.strip().rstrip("/")

    for suffix in ("/wp-json/wc/v3", "/wp-json"):
        if cleaned.endswith(suffix):
            cleaned = cleaned[:-len(suffix)]

    return cleaned.rstrip("/")


def store_host() -> str:
    url, _, _ = credentials()

    if not url:
        return ""

    return urlsplit(store_base(url)).netloc


def auth_for(url, key, secret, params=None):
    merged = dict(params or {})

    if url.startswith("https://"):
        return (key, secret), merged

    merged["consumer_key"] = key
    merged["consumer_secret"] = secret

    return None, merged


def public_url(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def fetch_customers() -> list[dict]:
    rows = _fetch_collection("customers")

    normalized = [normalize_customer(row) for row in rows]

    return [
        row for row in normalized
        if row["external_id"] and row["external_id"] != "0"
    ]


def fetch_orders() -> list[dict]:
    rows = _fetch_collection("orders")

    normalized = [normalize_order(row) for row in rows]

    return [
        row for row in normalized
        if row["external_id"] and row["external_id"] != "0"
    ]


def push_status(external_id: str, status: str) -> None:
    _request(
        "PUT",
        f"/wp-json/wc/v3/orders/{external_id}",
        json_body={"status": status},
    )


def normalize_customer(raw: dict) -> dict:
    billing = raw.get("billing") or {}

    first = (
        raw.get("first_name")
        or billing.get("first_name")
        or ""
    ).strip()

    last = (
        raw.get("last_name")
        or billing.get("last_name")
        or ""
    ).strip()

    name = " ".join(
        part for part in (first, last) if part
    )

    if not name:
        name = (
            raw.get("username")
            or f"Customer {raw.get('id', '')}"
        ).strip()

    return {
        "external_id": str(raw.get("id", "")).strip(),
        "name": name,
        "email": (
            raw.get("email")
            or billing.get("email")
            or ""
        ).strip(),
        "phone": (billing.get("phone") or "").strip(),
        "address": format_address(billing),
    }


def normalize_order(raw: dict) -> dict:
    billing = raw.get("billing") or {}

    first = (billing.get("first_name") or "").strip()
    last = (billing.get("last_name") or "").strip()

    customer_id = raw.get("customer_id")
    created = str(raw.get("date_created") or "")

    return {
        "external_id": str(raw.get("id", "")).strip(),
        "customer_external_id": (
            ""
            if customer_id in (None, "", 0, "0")
            else str(customer_id)
        ),
        "name": (
            " ".join(
                part for part in (first, last) if part
            )
            or "Guest customer"
        ),
        "email": (billing.get("email") or "").strip(),
        "phone": (billing.get("phone") or "").strip(),
        "address": format_address(billing),
        "order_date": created[:10] if len(created) >= 10 else created,
        "total": money_to_float(raw.get("total")),
        "status": (
            str(raw.get("status") or "pending").strip()
            or "pending"
        ),
        "summary": line_summary(raw.get("line_items") or []),
    }


def format_address(billing: dict) -> str:
    parts = [
        billing.get("address_1"),
        billing.get("address_2"),
        billing.get("city"),
        billing.get("state"),
        billing.get("postcode"),
        billing.get("country"),
    ]

    return ", ".join(
        str(part).strip()
        for part in parts
        if part and str(part).strip()
    )


def line_summary(items: list) -> str:
    names = []

    for item in items:
        if not isinstance(item, dict):
            continue

        name = str(item.get("name") or "").strip()

        if not name:
            continue

        quantity = item.get("quantity") or 1

        try:
            count = int(quantity)
        except (TypeError, ValueError):
            count = 1

        names.append(
            name if count <= 1 else f"{count} x {name}"
        )

    return ", ".join(names)[:180]


def money_to_float(value: object) -> float:
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return 0.0


def _fetch_collection(resource: str) -> list[dict]:
    collected = []

    for page in range(1, MAX_PAGES + 1):
        batch = _request(
            "GET",
            f"/wp-json/wc/v3/{resource}",
            params={
                "per_page": PAGE_SIZE,
                "page": page,
            },
        )

        if not isinstance(batch, list):
            raise WooCommerceError(
                f"WooCommerce returned an unexpected {resource} response."
            )

        collected.extend(
            item for item in batch
            if isinstance(item, dict)
        )

        if len(batch) < PAGE_SIZE:
            break

    return collected


def _request(
    method: str,
    path: str,
    params: dict | None = None,
    json_body: dict | None = None,
):
    url, key, secret = credentials()

    if not (url and key and secret):
        raise WooCommerceError(
            "WooCommerce credentials are not configured."
        )

    base = store_base(url)

    if not (
        base.startswith("https://")
        or base.startswith("http://")
    ):
        raise WooCommerceError(
            "WOO_STORE_URL must start with http:// or https://"
        )

    endpoint = base + path

    auth, query = auth_for(
        endpoint,
        key,
        secret,
        params,
    )

    try:
        with httpx.Client(
            timeout=20.0,
            headers={"User-Agent": "ShopConnect/1.0"},
            follow_redirects=False,
        ) as client:

            response = client.request(
                method,
                endpoint,
                params=query,
                auth=auth,
                json=json_body,
            )

            # Retry HTTP local stores using Basic Authentication.
            if (
                response.status_code == 401
                and endpoint.startswith("http://")
            ):
                response = client.request(
                    method,
                    endpoint,
                    params=params or {},
                    auth=(key, secret),
                    json=json_body,
                )

    except httpx.HTTPError as exc:
        raise WooCommerceError(
            f"Could not reach WooCommerce: {exc.__class__.__name__}"
        ) from exc

    if response.status_code in (301, 302, 307, 308):
        raise WooCommerceError(
            "WooCommerce redirected the request. Check the store URL "
            "and whether the site requires HTTPS."
        )

    if response.status_code == 401:
        raise WooCommerceError(
            "WooCommerce returned HTTP 401: "
            + _error_message(response)
        )

    if response.status_code == 403:
        raise WooCommerceError(
            "WooCommerce returned HTTP 403: "
            + _error_message(response)
        )

    if response.status_code == 404:
        raise WooCommerceError(
            "WooCommerce REST route not found. Check the store URL "
            "and make sure WooCommerce is activated."
        )

    if response.status_code >= 400:
        raise WooCommerceError(
            f"WooCommerce returned HTTP {response.status_code}: "
            f"{_error_message(response)}"
        )

    if response.status_code == 204 or not response.content:
        return {}

    try:
        return response.json()
    except ValueError as exc:
        raise WooCommerceError(
            "WooCommerce returned a response that was not JSON."
        ) from exc


def _error_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text[:500] or "No readable error message."

    if isinstance(payload, dict):
        message = str(payload.get("message") or "").strip()

        if message:
            return message

        code = str(payload.get("code") or "").strip()

        if code:
            return code

    return "The store rejected the request."
