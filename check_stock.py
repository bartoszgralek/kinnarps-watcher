#!/usr/bin/env python3
"""
Lightweight, 0-token stock watcher for Brastech (WooCommerce) product pages.
Uses only Python standard library (no pip installs, no browser, no LLM calls).
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import os
import re
import smtplib
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any

DEFAULT_URL = "https://brastech.pl/fotel-biurowy-kinnarps-plus-6000-freefloat-z-zaglowkiem/"
STATE_FILE = Path(__file__).with_name("state.json")
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


def fetch_html(url: str, timeout: int = 25) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "pl-PL,pl;q=0.9,en;q=0.8",
            "Cache-Control": "no-cache",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, errors="replace")


def parse_product_status(page_html: str, url: str) -> dict[str, Any]:
    """Extract availability, price, stock label, and product metadata."""
    product_name: str | None = None
    sku: str | None = None
    price: str | None = None
    currency: str = "PLN"
    schema_availability: str | None = None

    # 1. Primary signal: JSON-LD @type: Product (Rank Math / WooCommerce)
    ld_blocks = re.findall(
        r"<script[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
        page_html,
        flags=re.S | re.I,
    )
    for raw_block in ld_blocks:
        try:
            data = json.loads(raw_block.strip())
        except json.JSONDecodeError:
            continue

        nodes = data.get("@graph", [data]) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        for node in nodes:
            if not isinstance(node, dict):
                continue
            node_type = node.get("@type")
            is_product = node_type == "Product" or (
                isinstance(node_type, list) and "Product" in node_type
            )
            if not is_product:
                continue

            if node.get("name"):
                product_name = html_lib.unescape(str(node["name"])).strip()
            if node.get("sku"):
                sku = str(node["sku"]).strip()

            offers = node.get("offers")
            if isinstance(offers, list) and offers:
                offers = offers[0]
            if isinstance(offers, dict):
                if offers.get("availability"):
                    schema_availability = str(offers["availability"]).strip()
                if offers.get("price") is not None:
                    price = str(offers["price"]).strip()
                if offers.get("priceCurrency"):
                    currency = str(offers["priceCurrency"]).strip()
            break

    # 2. Secondary signal: Twitter/OpenGraph meta tag (contains exact count like "19 w magazynie")
    meta_stock_label: str | None = None
    m_meta = re.search(
        r"<meta[^>]+name=[\"']twitter:data2[\"'][^>]+content=[\"']([^\"']+)[\"']",
        page_html,
        flags=re.I,
    )
    if not m_meta:
        m_meta = re.search(
            r"<meta[^>]+content=[\"']([^\"']+)[\"'][^>]+name=[\"']twitter:data2[\"']",
            page_html,
            flags=re.I,
        )
    if m_meta:
        meta_stock_label = html_lib.unescape(m_meta.group(1)).strip()

    # 3. Tertiary signal: GTM4WP embedded product JSON
    gtm_stock_status: str | None = None
    gtm_stock_level: int | None = None
    m_gtm = re.search(
        r"\"stocklevel\"\s*:\s*(\d+|null)\s*,\s*\"stockstatus\"\s*:\s*\"([^\"]+)\"",
        page_html,
    )
    if m_gtm:
        if m_gtm.group(1).isdigit():
            gtm_stock_level = int(m_gtm.group(1))
        gtm_stock_status = m_gtm.group(2).strip().lower()

    # Determine final boolean availability
    in_stock: bool | None = None
    if schema_availability:
        avail_lower = schema_availability.lower()
        if "instock" in avail_lower or "limitedavailability" in avail_lower or "onlineonly" in avail_lower:
            in_stock = True
        elif "outofstock" in avail_lower or "soldout" in avail_lower or "discontinued" in avail_lower:
            in_stock = False

    if in_stock is None and gtm_stock_status:
        if gtm_stock_status == "instock":
            in_stock = True
        elif gtm_stock_status == "outofstock":
            in_stock = False

    if in_stock is None and meta_stock_label:
        label_lower = meta_stock_label.lower()
        if "brak w magazynie" in label_lower or "niedostęp" in label_lower:
            in_stock = False
        elif "w magazynie" in label_lower or "dostęp" in label_lower:
            in_stock = True

    if in_stock is None:
        raise RuntimeError(
            "Nie udało się jednoznacznie odczytać statusu dostępności ze strony "
            "(struktura HTML mogła się zmienić)."
        )

    return {
        "url": url,
        "name": product_name or "Fotel Kinnarps PLUS 6000 FreeFloat",
        "sku": sku,
        "price": price,
        "currency": currency,
        "status": "in_stock" if in_stock else "out_of_stock",
        "in_stock": in_stock,
        "schema_availability": schema_availability,
        "stock_label": meta_stock_label,
        "stock_level": gtm_stock_level,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"status": "out_of_stock"}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"status": "out_of_stock"}


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def send_email(subject: str, body: str) -> bool:
    host = os.getenv("SMTP_HOST", "").strip()
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASS", "").strip()
    to_addr = os.getenv("EMAIL_TO", "").strip()
    from_addr = os.getenv("EMAIL_FROM", "").strip() or user
    port = int(os.getenv("SMTP_PORT", "465").strip() or "465")

    if not all([host, user, password, to_addr]):
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to_addr
    msg.set_content(body)

    context = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=context, timeout=20) as server:
            server.login(user, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=20) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(user, password)
            server.send_message(msg)

    print(f"[OK] Wysłano email do {to_addr}")
    return True


def send_ntfy(title: str, body: str, click_url: str) -> bool:
    topic = os.getenv("NTFY_TOPIC", "").strip()
    if not topic:
        return False

    server = (os.getenv("NTFY_SERVER") or "https://ntfy.sh").strip().rstrip("/")
    endpoint = f"{server}/{urllib.parse.quote(topic)}"
    ascii_title = (
        title.translate(str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "acelnoszzACELNOSZZ"))
        .encode("ascii", errors="ignore")
        .decode("ascii")
        or "Fotel dostepny!"
    )
    req = urllib.request.Request(
        endpoint,
        data=body.encode("utf-8"),
        method="POST",
        headers={
            "Title": ascii_title,
            "Priority": "high",
            "Tags": "chair,tada",
            "Click": click_url,
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        if resp.status >= 400:
            raise RuntimeError(f"ntfy.sh zwróciło status {resp.status}")
    print(f"[OK] Wysłano powiadomienie ntfy.sh na temat '{topic}'")
    return True


def send_discord(body: str) -> bool:
    webhook_url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook_url:
        return False

    payload = json.dumps({"content": body}).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        if resp.status >= 400:
            raise RuntimeError(f"Discord zwrócił status {resp.status}")
    print("[OK] Wysłano powiadomienie na Discord")
    return True


def send_telegram(body: str) -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not (token and chat_id):
        return False

    endpoint = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = urllib.parse.urlencode(
        {"chat_id": chat_id, "text": body, "disable_web_page_preview": "false"}
    ).encode("utf-8")
    req = urllib.request.Request(endpoint, data=payload, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        if resp.status >= 400:
            raise RuntimeError(f"Telegram zwrócił status {resp.status}")
    print("[OK] Wysłano powiadomienie na Telegram")
    return True


def notify_all(info: dict[str, Any], is_test: bool = False) -> int:
    prefix = "[TEST] " if is_test else ""
    price_str = f"{info['price']} {info['currency']}" if info.get("price") else "brak danych"
    stock_str = info.get("stock_label") or info["status"]

    subject = f"{prefix}Fotel Kinnarps PLUS 6000 jest DOSTĘPNY w Brastech!"
    body = (
        f"{prefix}Fotel pojawił się w sklepie Brastech!\n\n"
        f"Produkt: {info['name']}\n"
        f"Status: {stock_str}\n"
        f"Cena: {price_str}\n"
        f"SKU: {info.get('sku') or '-'}\n"
        f"Link: {info['url']}\n"
        f"Sprawdzono (UTC): {info['checked_at']}\n"
    )

    sent_count = 0
    for channel_name, fn in [
        ("Email", lambda: send_email(subject, body)),
        ("ntfy.sh", lambda: send_ntfy(subject, body, info["url"])),
        ("Discord", lambda: send_discord(body)),
        ("Telegram", lambda: send_telegram(body)),
    ]:
        try:
            if fn():
                sent_count += 1
        except Exception as exc:  # noqa: BLE001
            print(f"[BŁĄD] Kanał {channel_name}: {exc}", file=sys.stderr)

    if sent_count == 0:
        print(
            "[UWAGA] Nie skonfigurowano żadnego kanału powiadomień "
            "(ustaw sekrety SMTP_* lub NTFY_TOPIC lub TELEGRAM_* lub DISCORD_WEBHOOK_URL).",
            file=sys.stderr,
        )
    return sent_count


def main() -> int:
    parser = argparse.ArgumentParser(description="Sprawdza dostępność fotela w sklepie Brastech.")
    parser.add_argument("--url", default=os.getenv("PRODUCT_URL") or DEFAULT_URL, help="URL produktu")
    parser.add_argument("--state-file", default=str(STATE_FILE), help="Ścieżka do pliku stanu JSON")
    parser.add_argument("--dry-run", action="store_true", help="Tylko sprawdź, nie wysyłaj powiadomień i nie zapisuj stanu")
    parser.add_argument(
        "--test-notify",
        action="store_true",
        help="Wymuś wysłanie testowego powiadomienia niezależnie od dostępności",
    )
    args = parser.parse_args()

    force_notify = args.test_notify or os.getenv("FORCE_NOTIFY", "").lower() in {"1", "true", "yes"}
    state_path = Path(args.state_file)
    prev_state = load_state(state_path)
    prev_status = prev_state.get("status", "out_of_stock")

    page_html = fetch_html(args.url)
    info = parse_product_status(page_html, args.url)

    print(
        f"Status: {info['status']} | Etykieta: {info['stock_label']} | "
        f"Cena: {info['price']} {info['currency']} | Poprzedni: {prev_status}"
    )

    if args.dry_run:
        print(json.dumps(info, indent=2, ensure_ascii=False))
        return 0

    if force_notify:
        print("Wymuszone testowe powiadomienie (FORCE_NOTIFY / --test-notify).")
        sent = notify_all(info, is_test=True)
        return 0 if sent > 0 else 1

    should_notify = info["in_stock"] and prev_status != "in_stock"
    status_changed = info["status"] != prev_status

    if should_notify:
        print("Produkt stał się DOSTĘPNY! Wysyłam powiadomienia...")
        sent = notify_all(info, is_test=False)
        if sent > 0:
            save_state(
                state_path,
                {
                    "status": info["status"],
                    "stock_label": info["stock_label"],
                    "price": info["price"],
                    "last_notified_at": info["checked_at"],
                },
            )
        else:
            return 1
    elif status_changed:
        # Np. wrócił na out_of_stock — zapisujemy stan, żeby przy kolejnym pojawieniu się znów powiadomić
        print(f"Zmiana stanu: {prev_status} -> {info['status']}. Aktualizuję {state_path.name}.")
        save_state(
            state_path,
            {
                "status": info["status"],
                "stock_label": info["stock_label"],
                "price": info["price"],
                "last_notified_at": prev_state.get("last_notified_at"),
            },
        )
    else:
        print("Brak zmian — nic nie wysyłam i nie modyfikuję stanu.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
