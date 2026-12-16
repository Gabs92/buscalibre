#!/usr/bin/env python3
"""Seguimiento de precios de una lista pública de Buscalibre.

Cada ejecución:
  1. Lee la lista pública y obtiene los enlaces de cada libro.
  2. Abre la página de cada libro y extrae el precio actual (y el "precio antes"
     que muestra la tienda, si existe).
  3. Guarda el precio del día en data/history.csv.
  4. Compara con el historial: si el precio actual es MÁS BAJO que todos los
     precios registrados antes, es una baja real y se envía un correo.
  5. Regenera REPORT.md con un resumen (actual, mínimo, máximo, "ofertas" falsas).
"""
from __future__ import annotations

import csv
import json
import os
import re
import smtplib
import statistics
import sys
import time
from dataclasses import dataclass
from datetime import date
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
HISTORY = ROOT / "data" / "history.csv"
REPORT = ROOT / "REPORT.md"
FIELDS = ["date", "book_id", "title", "url", "price", "list_price"]

LIST_URL = os.environ.get("LIST_URL", "https://www.buscalibre.cl/v2/libros_81329_l.html")
# Días distintos de historial necesarios antes de empezar a alertar.
MIN_HISTORY_DAYS = int(os.environ.get("MIN_HISTORY_DAYS", "7"))
# Baja mínima (en %) bajo el mínimo histórico para alertar; 0 = cualquier baja.
MIN_DROP_PCT = float(os.environ.get("MIN_DROP_PCT", "0"))
REQUEST_DELAY = float(os.environ.get("REQUEST_DELAY", "2"))
MAX_LIST_PAGES = 20

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; buscalibre-price-tracker/1.0; uso personal)",
    "Accept-Language": "es-CL,es;q=0.9",
}

PRODUCT_HREF = re.compile(r"/libro-[^/]+/[^/]+/p/\d+|/p/\d+")


@dataclass
class Book:
    book_id: str
    title: str
    url: str
    price: int | None
    list_price: int | None


# ---------------------------------------------------------------- parsing

def parse_clp(text: str | None) -> int | None:
    """'$ 12.990' -> 12990 ; '12990.0' -> 12990."""
    if text is None:
        return None
    text = str(text).strip()
    if re.fullmatch(r"\d+(\.\d{1,2})?", text):  # formato numérico (JSON-LD / itemprop)
        return int(round(float(text)))
    digits = re.sub(r"[^\d]", "", text.split(",")[0])
    return int(digits) if digits else None


def book_id_from_url(url: str) -> str:
    m = re.search(r"/p/(\d+)", url)
    return m.group(1) if m else urlparse(url).path.strip("/")


def parse_list_page(html: str, base_url: str) -> tuple[list[str], str | None]:
    """Devuelve (urls de libros, url de la página siguiente o None)."""
    soup = BeautifulSoup(html, "html.parser")
    urls: dict[str, None] = {}
    for a in soup.find_all("a", href=True):
        href = a["href"].split("#")[0].split("?")[0]
        if PRODUCT_HREF.search(href):
            urls[urljoin(base_url, href)] = None

    next_url = None
    nxt = soup.find("a", rel="next") or soup.find("link", rel="next")
    if nxt and nxt.get("href"):
        next_url = urljoin(base_url, nxt["href"])
    return list(urls), next_url


def _iter_jsonld(soup: BeautifulSoup):
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        stack = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                yield item
                stack.extend(v for v in item.values() if isinstance(v, (list, dict)))


def _first_text(soup: BeautifulSoup, class_patterns: list[str]) -> str | None:
    for pat in class_patterns:
        el = soup.find(class_=re.compile(pat, re.I))
        if el and el.get_text(strip=True):
            return el.get_text(" ", strip=True)
    return None


def parse_product_page(html: str, url: str) -> Book:
    soup = BeautifulSoup(html, "html.parser")
    title = None
    price = None

    # 1) JSON-LD (lo más estable)
    for item in _iter_jsonld(soup):
        types = item.get("@type")
        types = types if isinstance(types, list) else [types]
        if any(t in ("Product", "Book") for t in types):
            title = title or item.get("name")
            offers = item.get("offers")
            offers = offers if isinstance(offers, list) else [offers]
            for off in offers:
                if isinstance(off, dict):
                    p = off.get("price") or off.get("lowPrice")
                    if p is not None and price is None:
                        price = parse_clp(p)

    # 2) microdatos itemprop=price
    if price is None:
        el = soup.find(attrs={"itemprop": "price"})
        if el:
            price = parse_clp(el.get("content") or el.get_text())

    # 3) clases típicas de Buscalibre
    if price is None:
        price = parse_clp(_first_text(soup, [r"precioAhora", r"ped-precio", r"\bprecio\b"]))

    list_price = parse_clp(_first_text(soup, [r"precioAntes", r"precio-?antes", r"precio-?tachado"]))
    if list_price is not None and price is not None and list_price <= price:
        list_price = None

    if not title:
        meta = soup.find("meta", property="og:title")
        h1 = soup.find("h1")
        title = (meta and meta.get("content")) or (h1 and h1.get_text(strip=True)) or url
    return Book(book_id_from_url(url), title.strip(), url, price, list_price)


# ---------------------------------------------------------------- scraping

def fetch(session: requests.Session, url: str) -> str:
    for attempt in range(3):
        try:
            r = session.get(url, headers=HEADERS, timeout=30)
            r.raise_for_status()
            return r.text
        except requests.RequestException as e:
            if attempt == 2:
                raise
            print(f"  reintento {url}: {e}", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    raise AssertionError


def scrape() -> list[Book]:
    session = requests.Session()
    product_urls: dict[str, None] = {}
    page_url: str | None = LIST_URL
    seen_pages = set()
    while page_url and page_url not in seen_pages and len(seen_pages) < MAX_LIST_PAGES:
        seen_pages.add(page_url)
        urls, page_url = parse_list_page(fetch(session, page_url), page_url)
        for u in urls:
            product_urls[u] = None
        time.sleep(REQUEST_DELAY)

    if not product_urls:
        raise RuntimeError(
            "No se encontraron libros en la lista. ¿Cambió el HTML de Buscalibre o se bloqueó el acceso?"
        )
    print(f"{len(product_urls)} libros en la lista")

    books = []
    for u in product_urls:
        try:
            b = parse_product_page(fetch(session, u), u)
            print(f"  {b.price!s:>8}  {b.title}")
            books.append(b)
        except Exception as e:  # un libro fallido no debe detener el resto
            print(f"  ERROR {u}: {e}", file=sys.stderr)
        time.sleep(REQUEST_DELAY)
    return books


# ---------------------------------------------------------------- historial

def load_history() -> list[dict]:
    if not HISTORY.exists():
        return []
    with HISTORY.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def save_history(rows: list[dict]) -> None:
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    rows.sort(key=lambda r: (r["date"], r["book_id"]))
    with HISTORY.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def merge_today(history: list[dict], books: list[Book], today: str) -> list[dict]:
    """Agrega (o reemplaza) los precios de hoy."""
    fresh = {b.book_id for b in books if b.price is not None}
    rows = [r for r in history if not (r["date"] == today and r["book_id"] in fresh)]
    for b in books:
        if b.price is None:
            continue
        rows.append({
            "date": today, "book_id": b.book_id, "title": b.title, "url": b.url,
            "price": str(b.price), "list_price": "" if b.list_price is None else str(b.list_price),
        })
    return rows


def prior_prices(history: list[dict], book_id: str, today: str) -> list[tuple[str, int]]:
    return sorted((r["date"], int(r["price"])) for r in history
                  if r["book_id"] == book_id and r["date"] < today and r["price"])


def find_real_drops(history: list[dict], books: list[Book], today: str) -> list[dict]:
    """Baja real = precio de hoy menor que TODOS los precios registrados antes."""
    drops = []
    for b in books:
        if b.price is None:
            continue
        prev = prior_prices(history, b.book_id, today)
        if len({d for d, _ in prev}) < MIN_HISTORY_DAYS:
            continue
        prev_min = min(p for _, p in prev)
        threshold = prev_min * (1 - MIN_DROP_PCT / 100)
        if b.price < threshold:
            min_date = max(d for d, p in prev if p == prev_min)
            drops.append({
                "book": b, "prev_min": prev_min, "prev_min_date": min_date,
                "prev_max": max(p for _, p in prev),
                "pct": 100 * (prev_min - b.price) / prev_min,
                "days": len({d for d, _ in prev}),
            })
    return drops


# ---------------------------------------------------------------- reporte y correo

def clp(n: int | None) -> str:
    return "—" if n is None else "$" + f"{n:,}".replace(",", ".")


def build_report(history: list[dict], books: list[Book], today: str) -> str:
    lines = [
        "# Seguimiento de precios Buscalibre", "",
        f"Última actualización: {today} · Lista: {LIST_URL}", "",
        "**Oferta falsa?** = la tienda muestra un precio tachado, pero el precio actual "
        "no es menor que el mínimo ya registrado.", "",
        "| Libro | Hoy | Precio tachado | Mínimo histórico | Máximo histórico | Mediana | Días | Nota |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for b in sorted(books, key=lambda x: x.title.lower()):
        prices = [int(r["price"]) for r in history if r["book_id"] == b.book_id and r["price"]]
        prev = [p for _, p in prior_prices(history, b.book_id, today)]
        days = len({r["date"] for r in history if r["book_id"] == b.book_id})
        note = ""
        if b.price is None:
            note = "sin precio / agotado"
        elif prev and b.price < min(prev):
            note = "⬇️ mínimo histórico"
        elif b.list_price and prev and b.price >= min(prev):
            note = "⚠️ oferta falsa?"
        lines.append(
            f"| [{b.title}]({b.url}) | {clp(b.price)} | {clp(b.list_price)} | "
            f"{clp(min(prices) if prices else None)} | {clp(max(prices) if prices else None)} | "
            f"{clp(int(statistics.median(prices)) if prices else None)} | {days} | {note} |"
        )
    return "\n".join(lines) + "\n"


def send_email(drops: list[dict], today: str, test: bool = False) -> None:
    subject = f"📚 Baja real de precio en {len(drops)} libro(s) de Buscalibre"
    if test:
        subject = "[PRUEBA] " + subject
    body = [f"Precios más bajos que cualquier valor registrado antes ({today}):", ""]
    for d in drops:
        b = d["book"]
        body += [
            f"• {b.title}",
            f"  Hoy: {clp(b.price)}  (antes mínimo {clp(d['prev_min'])} el {d['prev_min_date']}, "
            f"máximo {clp(d['prev_max'])}; {d['pct']:.1f}% bajo el mínimo, {d['days']} días de historial)",
        ]
        if b.list_price:
            body.append(f"  La tienda dice que antes costaba {clp(b.list_price)}")
        body += [f"  {b.url}", ""]
    if test:
        body = ["ESTO ES UNA PRUEBA: el precio es inventado (10% menos que el real).", ""] + body
    text = "\n".join(body)
    print(text)

    user, password, to = (os.environ.get(k) for k in ("SMTP_USER", "SMTP_PASSWORD", "EMAIL_TO"))
    if not (user and password and to):
        if test:
            raise RuntimeError("Faltan los secretos SMTP_USER / SMTP_PASSWORD / EMAIL_TO")
        print("SMTP_USER / SMTP_PASSWORD / EMAIL_TO no configurados: no se envía correo.")
        return
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    msg.set_content(text)
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "465"))
    with smtplib.SMTP_SSL(host, port) as s:
        s.login(user, password)
        s.send_message(msg)
    print(f"Correo enviado a {to}")


def send_test_email(today: str) -> int:
    """Envía un aviso de ejemplo (con un libro del historial) para probar el correo."""
    history = load_history()
    if history:
        r = history[-1]
        price = int(r["price"])
        book = Book(r["book_id"], r["title"], r["url"], int(price * 0.9), None)
    else:
        price, book = 10000, Book("0", "Libro de ejemplo", LIST_URL, 9000, None)
    drop = {"book": book, "prev_min": price, "prev_min_date": r["date"] if history else today,
            "prev_max": price, "pct": 10.0, "days": 0}
    send_email([drop], today, test=True)
    return 0


def main() -> int:
    today = os.environ.get("TODAY", date.today().isoformat())
    if os.environ.get("TEST_EMAIL", "").lower() in ("1", "true"):
        return send_test_email(today)
    books = scrape()
    if not any(b.price is not None for b in books):
        print("No se pudo leer ningún precio.", file=sys.stderr)
        return 1
    history = load_history()
    drops = find_real_drops(history, books, today)
    history = merge_today(history, books, today)
    save_history(history)
    REPORT.write_text(build_report(history, books, today), encoding="utf-8")
    if drops:
        send_email(drops, today)
    else:
        print("Sin bajas reales hoy.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
