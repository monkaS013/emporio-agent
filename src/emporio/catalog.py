"""Store data layer: loads the CSVs and answers the questions the agent needs.

Every number the customer sees (prices, discounts, installments, stock, return
windows) is computed here, in plain Python, never by the LLM. The model only
decides *which* function to call and how to phrase the answer.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .text import compact, digits, normalize, tokens

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
PREFIX = "desafio_tecnico_ai_eng - "

PIX_DISCOUNT = 0.05
# (max installments, minimum installment value) from policy section 3.1.
# Assumption: "até 3x, sem mínimo (exceto abaixo de R$ 50)" is read as
# "an installment can never be below R$ 50".
INSTALLMENT_RULES = [(12, 100.0), (6, 80.0), (3, 50.0)]

STATUS_PT = {
    "pending": "aguardando pagamento",
    "confirmed": "pagamento confirmado, em separação",
    "shipped": "enviado",
    "delivered": "entregue",
    "cancelled": "cancelado",
}
PAYMENT_PT = {
    "pix": "PIX",
    "debit": "cartão de débito",
    "boleto": "boleto",
    "credit_3x": "cartão de crédito em 3x",
    "credit_6x": "cartão de crédito em 6x",
    "credit_12x": "cartão de crédito em 12x",
}
# Extra words customers use for each category (matched after normalize()).
CATEGORY_SYNONYMS = {
    1: ["guitarra", "guitarras"],
    2: ["baixo", "baixos", "contrabaixo"],
    3: ["bateria", "baterias", "percussao"],
    4: ["teclado", "teclados", "piano", "pianos", "sintetizador"],
    5: ["violao", "violoes"],
    6: ["flauta", "clarinete", "saxofone", "sax", "oboe", "madeiras"],
    7: ["trompete", "trombone", "tuba", "trompa", "metais"],
    8: ["violino", "viola", "violoncelo", "cello", "orquestrais"],
    9: ["ukulele", "ukuleles", "uke"],
}
STOPWORDS = {
    "tem", "tens", "temos", "voces", "vc", "vcs", "um", "uma", "uns", "umas", "o", "a", "os", "as",
    "de", "do", "da", "dos", "das", "para", "pra", "pro", "com", "e", "ou", "em", "no", "na",
    "qual", "quais", "quanto", "custa", "sai", "preco", "valor", "barato", "barata", "baratos",
    "mais", "menos", "bom", "boa", "algum", "alguma", "modelo", "modelos", "quero", "procuro",
    "ate", "r", "reais", "mil", "the", "do", "you", "have", "any", "under", "me",
}
PRICE_BEFORE = {"ate", "r", "menos", "acima", "abaixo", "por"}
PRICE_AFTER = {"mil", "reais"}
ACCESSORY_WORDS = {
    "corda", "cordas", "palheta", "palhetas", "cabo", "cabos", "case", "cases",
    "capa", "bag", "pedal", "pedais", "amplificador", "amplificadores", "amp",
    "afinador", "correia", "estante", "encordoamento",
}


@dataclass
class Product:
    id: int
    name: str
    category_id: int
    category: str
    price: float
    description: str
    stock: int
    status: str
    specs: dict = field(default_factory=dict)
    promo_percent: float | None = None
    promo_name: str | None = None

    # --- derived values -------------------------------------------------
    @property
    def sellable(self) -> bool:
        return self.status == "active" and self.stock > 0

    @property
    def availability(self) -> str:
        if self.status == "discontinued":
            return "descontinuado (não faz mais parte do catálogo)"
        if self.status == "coming_soon":
            return "em breve (ainda não disponível para venda)"
        if self.stock <= 0:
            return "esgotado no momento"
        if self.stock <= 3:
            return f"disponível, últimas {self.stock} unidades"
        return "disponível em estoque"

    @property
    def current_price(self) -> float:
        if self.promo_percent:
            return money(_d(self.price) * (1 - _d(self.promo_percent) / 100))
        return self.price

    @property
    def pix_price(self) -> float:
        # Policy 6.2: PIX discount does not stack on promotional prices.
        if self.promo_percent:
            return self.current_price
        return money(_d(self.price) * (1 - _d(PIX_DISCOUNT)))

    def to_summary(self) -> dict:
        out = {
            "product_id": self.id,
            "name": self.name,
            "category": self.category,
            "availability": self.availability,
            "price_brl": self.price,
        }
        if self.promo_percent:
            out["promotion"] = {
                "name": self.promo_name,
                "discount_percent": self.promo_percent,
                "promo_price_brl": self.current_price,
            }
        return out

    def to_detail(self) -> dict:
        out = self.to_summary()
        out.update(description=self.description, specs=self.specs)
        if not self.sellable:
            # No payment terms for something the customer cannot buy now.
            return out
        out.update(
            pix_price_brl=self.pix_price,
            pix_note=(
                "Promoção vigente: o desconto de 5% no PIX não se acumula."
                if self.promo_percent
                else "5% de desconto pagando no PIX."
            ),
            installments=installment_plan(self.current_price),
        )
        return out


def installment_plan(price: float) -> dict:
    """Best interest-free installment plan allowed by policy 3.1."""
    best = 1
    for n in range(2, 13):
        min_value = next(v for max_n, v in reversed(INSTALLMENT_RULES) if n <= max_n)
        if price / n >= min_value:
            best = n
    return {"max_installments": best, "installment_value_brl": money(_d(price) / best)}


def money(value) -> float:
    """Round to centavos, half-up, using exact decimal arithmetic.

    Binary floats turn 599.90 * 0.95 into 569.9049999... and round() then drops
    a centavo; callers pass Decimals built with _d() so 569.905 -> 569.91.
    """
    return float(Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _stem(token: str) -> str:
    """Crude plural folding: 'eletricos' -> 'eletrico', 'cordas' -> 'corda'."""
    return token[:-1] if len(token) > 4 and token.endswith("s") and not token[-2].isdigit() else token


def _d(x) -> Decimal:
    return Decimal(str(x))


@dataclass
class Customer:
    id: int
    name: str
    phone: str
    email: str
    city: str


@dataclass
class Order:
    id: int
    customer_id: int
    order_date: date
    status: str
    total: float
    payment_method: str
    tracking_code: str
    estimated_delivery: date | None
    notes: str
    items: list[tuple[int, int]] = field(default_factory=list)  # (product_id, qty)


def _read(name: str, data_dir: Path) -> list[dict]:
    with open(data_dir / f"{PREFIX}{name}.csv", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _date(value: str) -> date | None:
    return date.fromisoformat(value) if value.strip() else None


class Catalog:
    def __init__(self, data_dir: Path = DATA_DIR):
        self.categories = {int(r["category_id"]): r["name"] for r in _read("categories", data_dir)}
        active_promos = {
            int(r["product_id"]): (float(r["discount_percent"]), r["description"])
            for r in _read("promotions", data_dir)
            if r["is_active"].strip() == "1"
        }
        self.products: dict[int, Product] = {}
        for r in _read("products", data_dir):
            pid = int(r["product_id"])
            promo = active_promos.get(pid)
            try:
                specs = json.loads(r["specs"]) if r["specs"] else {}
            except json.JSONDecodeError:
                specs = {}
            self.products[pid] = Product(
                id=pid,
                name=r["name"].strip(),
                category_id=int(r["category_id"]),
                category=self.categories.get(int(r["category_id"]), "?"),
                price=float(r["price_brl"]),
                description=r["description"].strip(),
                stock=int(float(r["stock_quantity"] or 0)),
                status=r["status"].strip(),
                specs=specs,
                promo_percent=promo[0] if promo else None,
                promo_name=promo[1] if promo else None,
            )
        self.customers = {
            int(r["customer_id"]): Customer(
                int(r["customer_id"]), r["name"], r["phone"], r["email"], r["city"]
            )
            for r in _read("customers", data_dir)
        }
        self.orders: dict[int, Order] = {}
        for r in _read("orders", data_dir):
            oid = int(r["order_id"])
            self.orders[oid] = Order(
                id=oid,
                customer_id=int(r["customer_id"]),
                order_date=date.fromisoformat(r["order_date"]),
                status=r["status"].strip(),
                total=float(r["total_brl"]),
                payment_method=r["payment_method"].strip(),
                tracking_code=r["tracking_code"].strip(),
                estimated_delivery=_date(r["estimated_delivery"]),
                notes=r["notes"].strip(),
            )
        for r in _read("order_items", data_dir):
            order = self.orders.get(int(r["order_id"]))
            if order:
                order.items.append((int(r["product_id"]), int(r["quantity"])))

    # --- categories ------------------------------------------------------
    def resolve_category(self, text: str | None) -> int | None:
        if not text:
            return None
        norm = normalize(text)
        for cid, name in self.categories.items():
            if normalize(name) == norm:
                return cid
        for cid, words in CATEGORY_SYNONYMS.items():
            if any(w in tokens(norm) for w in words):
                return cid
        return None

    def list_categories(self) -> list[dict]:
        out = []
        for cid, name in self.categories.items():
            in_cat = [p for p in self.products.values() if p.category_id == cid]
            out.append(
                {
                    "category": name,
                    "products_available": sum(p.sellable for p in in_cat),
                    "price_range_brl": (
                        [min(p.current_price for p in in_cat if p.sellable),
                         max(p.current_price for p in in_cat if p.sellable)]
                        if any(p.sellable for p in in_cat) else None
                    ),
                }
            )
        return out

    # --- products --------------------------------------------------------
    def _category_of_word(self, word: str) -> int | None:
        for cid, name in self.categories.items():
            if word in tokens(name) and len(word) > 3:
                return cid
        for cid, words in CATEGORY_SYNONYMS.items():
            if word in words:
                return cid
        return None

    def parse_query(self, query: str) -> tuple[int | None, list[str]]:
        """Split a free-text query into (category implied by it, search tokens).

        Drops filler words ("tem", "um", "barato"...), prices ("até 8000",
        "8 mil") and category words, which become a category filter instead of
        a name match: "guitarra yamaha" means Yamaha *guitars*.
        """
        raw = tokens(query)
        cat_id, out = None, []
        for i, t in enumerate(raw):
            prev = raw[i - 1] if i else ""
            nxt = raw[i + 1] if i + 1 < len(raw) else ""
            if t in STOPWORDS:
                continue
            if t.isdigit() and (len(t) >= 4 or prev in PRICE_BEFORE or nxt in PRICE_AFTER):
                continue
            cid = self._category_of_word(t)
            if cid is not None:
                cat_id = cat_id or cid
                continue
            out.append(t)
        return cat_id, out

    def _match(self, product: Product, q_tokens: list[str], q_compact: str) -> tuple[float, int]:
        """(score, name hits). Score 0 means no match. Every token must match."""
        name_compact = compact(product.name)
        # Shortcut for model codes written differently ("gd-20", "GD 20"). Only
        # for codes with letters AND digits: plain words glued together create
        # false hits ("conCERT ELEtrico" contains "tele").
        if (len(q_compact) >= 4 and any(c.isalpha() for c in q_compact)
                and any(c.isdigit() for c in q_compact) and q_compact in name_compact):
            return 100.0, len(q_tokens) or 1
        if not q_tokens:
            return 1.0, 0
        name_tokens = {_stem(t) for t in tokens(product.name)}
        body_tokens = {_stem(t) for t in tokens(" ".join([product.description, " ".join(map(str, product.specs.values()))]))}
        score, name_hits = 0.0, 0
        for t in map(_stem, q_tokens):
            if any(ch.isdigit() for ch in t):
                # Model codes and numbers ("GD20", "D-8", "7 cordas") must match
                # exactly: a wrong code is a different product with another price.
                if t in name_tokens or (len(t) >= 2 and t in name_compact):
                    score, name_hits = score + 3, name_hits + 1
                elif t in body_tokens:
                    score += 1
                else:
                    return 0.0, 0
            elif t in name_tokens:
                score, name_hits = score + 3, name_hits + 1
            elif len(t) >= 3 and any(nt.startswith(t) for nt in name_tokens):
                score, name_hits = score + 2, name_hits + 1
            elif t in body_tokens:
                score += 1
            else:
                return 0.0, 0
        return score, name_hits

    def _ranked(self, query: str | None, cat_id: int | None, only_available: bool,
                min_price: float | None = None, max_price: float | None = None) -> list[Product]:
        q_tokens: list[str] = []
        q_compact = ""
        if query:
            q_cat, q_tokens = self.parse_query(query)
            cat_id = cat_id or q_cat
            q_compact = "".join(q_tokens)
        scored = []
        for p in self.products.values():
            if cat_id is not None and p.category_id != cat_id:
                continue
            if only_available and not p.sellable:
                continue
            if min_price is not None and p.current_price < min_price:
                continue
            if max_price is not None and p.current_price > max_price:
                continue
            s, hits = self._match(p, q_tokens, q_compact)
            if s > 0:
                scored.append((s, hits, p))
        # When some product matches by name, drop the ones matched only through
        # their description ("Ibanez" should not return a Yamaha that mentions Ibanez).
        if any(hits for _, hits, _ in scored):
            scored = [x for x in scored if x[1] or not q_tokens]
        scored.sort(key=lambda x: (-x[0], x[2].current_price))
        return [p for _, _, p in scored]

    def search_products(
        self,
        query: str | None = None,
        category: str | None = None,
        min_price: float | None = None,
        max_price: float | None = None,
        only_available: bool = True,
        limit: int = 8,
    ) -> dict:
        cat_id = self.resolve_category(category) if category else None
        if category and cat_id is None:
            return {"results": [], "note": f"Categoria '{category}' não existe no catálogo.",
                    "categories": list(self.categories.values())}
        if query and cat_id is None:
            cat_id = self.parse_query(query)[0]
        found = self._ranked(query, cat_id, only_available, min_price, max_price)
        out: dict = {"total_found": len(found), "results": [p.to_summary() for p in found[:limit]]}
        if len(found) > limit:
            out["note"] = f"Mostrando {limit} de {len(found)}; refine por preço ou modelo."
        if not found and query and only_available:
            # The product may exist but not be for sale (sold out, discontinued,
            # coming soon): say so instead of "we don't have it" (policy 7.3).
            unavailable = self._ranked(query, cat_id, False, min_price, max_price)
            if unavailable:
                out["results"] = [p.to_summary() for p in unavailable[:limit]]
                out["total_found"] = 0
                out["note"] = ("Nenhum item à venda corresponde à busca, mas estes existem no "
                               "catálogo e NÃO estão disponíveis agora (veja availability). "
                               "Informe o status e ofereça alternativas disponíveis.")
                out["similar_available"] = self.alternatives(unavailable[0])
        if not found and cat_id is not None and not any(p.category_id == cat_id for p in self.products.values()):
            out["note"] = (
                f"A categoria {self.categories[cat_id]} existe, mas não há nenhum "
                "instrumento cadastrado nela no momento. Não ofereça itens dessa categoria."
            )
        return out

    def find_products(self, name_or_id: str | int) -> list[Product]:
        """Best matches for a product name: one item, several tied, or none."""
        text = str(name_or_id).strip()
        if text.isdigit():
            p = self.products.get(int(text))
            return [p] if p else []
        q_cat, q_tokens = self.parse_query(text)
        if not q_tokens:
            return []  # only a category or filler: not a product name
        q_compact = "".join(q_tokens)
        scored = []
        for p in self.products.values():
            if q_cat is not None and p.category_id != q_cat:
                continue
            s, hits = self._match(p, q_tokens, q_compact)
            if s > 0 and hits:
                scored.append((s, p))
        if not scored:
            return []
        top = max(s for s, _ in scored)
        return [p for s, p in scored if s == top]

    def find_product(self, name_or_id: str | int) -> Product | None:
        matches = self.find_products(name_or_id)
        return matches[0] if len(matches) == 1 else None

    def alternatives(self, product: Product, n: int = 3) -> list[dict]:
        pool = [p for p in self.products.values()
                if p.category_id == product.category_id and p.sellable and p.id != product.id]
        pool.sort(key=lambda p: abs(p.current_price - product.current_price))
        return [p.to_summary() for p in pool[:n]]

    def product_details(self, name_or_id: str | int) -> dict:
        matches = self.find_products(name_or_id)
        if not matches:
            return {"found": False, "note": f"Nenhum produto corresponde a '{name_or_id}'. "
                                            "Não informe preço; ofereça buscar no catálogo."}
        if len(matches) > 1:
            return {"found": False, "ambiguous": True,
                    "note": "Mais de um produto corresponde; pergunte ao cliente qual deles.",
                    "candidates": [p.to_summary() for p in matches[:6]]}
        p = matches[0]
        out = {"found": True, **p.to_detail()}
        if not p.sellable:
            out["similar_available"] = self.alternatives(p)
        return out

    def active_promotions(self) -> list[dict]:
        promos = [p for p in self.products.values() if p.promo_percent and p.sellable]
        return [p.to_summary() for p in sorted(promos, key=lambda p: -p.promo_percent)]

    # --- orders ----------------------------------------------------------
    def customer_matches(self, customer: Customer, contact: str) -> bool:
        """Exact match on e-mail, or on the full phone with area code (DDD)."""
        contact = (contact or "").strip()
        if "@" in contact:
            return normalize(contact) == normalize(customer.email)
        return _phone_key(contact) is not None and _phone_key(contact) == _phone_key(customer.phone)

    # One message for every failure, so the response never reveals whether an
    # order number or a contact exists in the database.
    _VERIFY_FAILED = {"found": False, "verification_failed": True,
                      "note": "Não encontrei pedido com esses dados. Confira o número do pedido e "
                              "o telefone (com DDD) ou e-mail usados na compra."}

    def lookup_orders(self, contact: str, order_id: int | None, today: date) -> dict:
        """Orders visible to whoever proves the phone or e-mail on file (LGPD)."""
        if order_id is not None:
            order = self.orders.get(int(order_id))
            customer = self.customers.get(order.customer_id) if order else None
            if customer is None or not self.customer_matches(customer, contact):
                return dict(self._VERIFY_FAILED)
            return {"found": True, "customer_first_name": customer.name.split()[0],
                    "orders": [self._order_view(order, today)]}
        matches = [c for c in self.customers.values() if self.customer_matches(c, contact)]
        if len(matches) != 1:  # none, or ambiguous: never guess whose orders to show
            return dict(self._VERIFY_FAILED)
        customer = matches[0]
        orders = sorted((o for o in self.orders.values() if o.customer_id == customer.id),
                        key=lambda o: o.order_date, reverse=True)
        if not orders:  # same answer as an unknown contact, so it does not confirm who is a customer
            return dict(self._VERIFY_FAILED)
        return {"found": True, "customer_first_name": customer.name.split()[0],
                "orders": [self._order_view(o, today) for o in orders]}

    def _order_view(self, order: Order, today: date) -> dict:
        items = [
            {"product": self.products[pid].name if pid in self.products else f"#{pid}", "quantity": qty}
            for pid, qty in order.items
        ]
        view = {
            "order_id": order.id,
            "order_date": order.order_date.isoformat(),
            "status": STATUS_PT.get(order.status, order.status),
            "items": items,
            "total_charged_brl": order.total,
            "payment": PAYMENT_PT.get(order.payment_method, order.payment_method),
        }
        if order.tracking_code:
            view["tracking_code"] = order.tracking_code
        if order.estimated_delivery:
            view["estimated_delivery"] = order.estimated_delivery.isoformat()
        if order.notes:
            view["notes"] = order.notes
        view["return_and_warranty"] = return_eligibility(order, today)
        return view


def _phone_key(phone: str) -> str | None:
    """DDD + number, without country code. None if it is not a full BR phone."""
    d = digits(phone)
    if d.startswith("55") and len(d) in (12, 13):
        d = d[2:]
    return d if len(d) in (10, 11) else None


def return_eligibility(order: Order, today: date) -> dict:
    """Apply policy sections 4 and 8 to one order, with the dates spelled out.

    Assumption (documented in README): the data has no real delivery date, so
    for delivered orders `estimated_delivery` is used as the receipt date.
    """
    if order.status == "cancelled":
        return {"applies": False, "reason": "Pedido cancelado; não há produto a devolver."}
    if order.status != "delivered":
        return {"applies": False,
                "reason": "Pedido ainda não entregue. Os prazos de devolução contam a partir do recebimento."}
    received = order.estimated_delivery or order.order_date
    regret_until = received + timedelta(days=7)
    defect_exchange_until = order.order_date + timedelta(days=30)
    legal_warranty_until = received + timedelta(days=90)
    return {
        "applies": True,
        "received_on_assumed": received.isoformat(),
        "today": today.isoformat(),
        "regret_return_7d": {"deadline": regret_until.isoformat(), "within": today <= regret_until},
        "preference_exchange_7d": {"deadline": regret_until.isoformat(), "within": today <= regret_until},
        "defect_exchange_at_store_30d": {"deadline": defect_exchange_until.isoformat(),
                                         "within": today <= defect_exchange_until},
        "legal_warranty_90d": {"deadline": legal_warranty_until.isoformat(),
                               "within": today <= legal_warranty_until},
        "after_deadlines": "Fora desses prazos, defeito é tratado pela garantia do fabricante "
                           "(6 meses a 2 anos, conforme certificado); a loja pode intermediar.",
    }
