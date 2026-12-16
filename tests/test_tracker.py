import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tracker as t  # noqa: E402

LIST_HTML = """
<div class="producto"><a href="/libro-cien-anos/9788497592208/p/111">Cien años</a></div>
<div class="producto"><a href="https://www.buscalibre.cl/libro-rayuela/9788437604572/p/222?x=1">Rayuela</a></div>
<a href="/libro-rayuela/9788437604572/p/222">dup</a>
<a href="/v2/otra-cosa.html">no</a>
<a rel="next" href="/v2/libros_81329_l.html?page=2">sig</a>
"""

PRODUCT_JSONLD = """<html><head><script type="application/ld+json">
{"@context":"https://schema.org","@type":"Product","name":"Rayuela",
 "offers":{"@type":"Offer","price":"15990","priceCurrency":"CLP"}}
</script></head><body><p class="precioAntes">$ 19.990</p></body></html>"""

PRODUCT_CLASSES = """<html><body><h1>Cien años de soledad</h1>
<p class="precioAntes">$ 20.000</p><p class="precioAhora margin-0"><strong>$ 12.990</strong></p>
</body></html>"""


def test_parse_clp():
    assert t.parse_clp("$ 12.990") == 12990
    assert t.parse_clp("12990.0") == 12990
    assert t.parse_clp("$12.990,00") == 12990
    assert t.parse_clp("") is None


def test_list_page():
    urls, nxt = t.parse_list_page(LIST_HTML, "https://www.buscalibre.cl/v2/libros_81329_l.html")
    assert urls == [
        "https://www.buscalibre.cl/libro-cien-anos/9788497592208/p/111",
        "https://www.buscalibre.cl/libro-rayuela/9788437604572/p/222",
    ]
    assert nxt == "https://www.buscalibre.cl/v2/libros_81329_l.html?page=2"


def test_product_jsonld():
    b = t.parse_product_page(PRODUCT_JSONLD, "https://x/libro-rayuela/1/p/222")
    assert (b.book_id, b.title, b.price, b.list_price) == ("222", "Rayuela", 15990, 19990)


def test_product_classes():
    b = t.parse_product_page(PRODUCT_CLASSES, "https://x/libro-cien/1/p/111")
    assert (b.title, b.price, b.list_price) == ("Cien años de soledad", 12990, 20000)


def _hist(prices):
    return [{"date": f"2026-01-{i + 1:02d}", "book_id": "1", "title": "L", "url": "u",
             "price": str(p), "list_price": ""} for i, p in enumerate(prices)]


def test_fake_offer_is_not_alerted(monkeypatch):
    monkeypatch.setattr(t, "MIN_HISTORY_DAYS", 3)
    hist = _hist([10000, 10000, 13000, 13000])
    # "oferta": precio tachado 13.000 -> 10.500, pero antes ya estuvo a 10.000
    b = t.Book("1", "L", "u", 10500, 13000)
    assert t.find_real_drops(hist, [b], "2026-02-01") == []


def test_real_drop_alerted_once(monkeypatch):
    monkeypatch.setattr(t, "MIN_HISTORY_DAYS", 3)
    hist = _hist([10000, 11000, 12000])
    b = t.Book("1", "L", "u", 9500, None)
    drops = t.find_real_drops(hist, [b], "2026-02-01")
    assert len(drops) == 1 and drops[0]["prev_min"] == 10000
    # al día siguiente, mismo precio: no se repite la alerta
    hist = t.merge_today(hist, [b], "2026-02-01")
    assert t.find_real_drops(hist, [b], "2026-02-02") == []


def test_not_enough_history(monkeypatch):
    monkeypatch.setattr(t, "MIN_HISTORY_DAYS", 7)
    assert t.find_real_drops(_hist([10000, 12000]), [t.Book("1", "L", "u", 5000, None)], "2026-02-01") == []


def test_min_drop_pct(monkeypatch):
    monkeypatch.setattr(t, "MIN_HISTORY_DAYS", 1)
    monkeypatch.setattr(t, "MIN_DROP_PCT", 5)
    hist = _hist([10000])
    assert t.find_real_drops(hist, [t.Book("1", "L", "u", 9800, None)], "2026-02-01") == []
    assert len(t.find_real_drops(hist, [t.Book("1", "L", "u", 9400, None)], "2026-02-01")) == 1
