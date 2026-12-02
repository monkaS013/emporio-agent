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
            return round(self.price * (1 - self.promo_percent / 100), 2)
        return self.price

    @property
    def pix_price(self) -> float:
        # Policy 6.2: PIX discount does not stack on promotional prices.
        if self.promo_percent:
            return self.current_price
        return round(self.price * (1 - PIX_DISCOUNT), 2)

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
        out.update(
            description=self.description,
            specs=self.specs,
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
    return {"max_installments": best, "installment_value_brl": round(price / best, 2)}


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
    def _score(self, product: Product, query: str) -> float:
        q_compact = compact(query)
        name_compact = compact(product.name)
        if q_compact and q_compact in name_compact:
            return 100.0
        q_tokens = [t for t in tokens(query) if len(t) > 1]
        if not q_tokens:
            return 0.0
        name_tokens = set(tokens(product.name))
        body = normalize(" ".join([product.description, product.category, json.dumps(product.specs, ensure_ascii=False)]))
        # Model codes ("GD20", "214ce") must be present: a wrong code means a
        # different product, and quoting the wrong price is worse than asking.
        for t in q_tokens:
            if any(ch.isdigit() for ch in t) and t not in name_compact:
                return 0.0
        score = 0.0
        for t in q_tokens:
            if t in name_tokens or any(nt.startswith(t) for nt in name_tokens if len(t) >= 3):
                score += 3
            elif t in body:
                score += 1
        # Require most of the query to be found, so "Takamine XYZ123" does not
        # silently match every Takamine.
        return score if score >= len(q_tokens) else 0.0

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
        if query and cat_id is None and len(tokens(query)) == 1:
            # A bare category word ("violões") is a category filter, not a name search.
            cat_id = self.resolve_category(query)
            if cat_id is not None:
                query = None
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
            s = self._score(p, query) if query else 1.0
            if s > 0:
                scored.append((s, p))
        scored.sort(key=lambda sp: (-sp[0], sp[1].current_price))
        results = [p.to_summary() for _, p in scored[:limit]]
        out = {"total_found": len(scored), "results": results}
        if len(scored) > limit:
            out["note"] = f"Mostrando {limit} de {len(scored)}; refine por preço ou modelo."
        if not scored and cat_id is not None and not any(p.category_id == cat_id for p in self.products.values()):
            out["note"] = (
                f"A categoria {self.categories[cat_id]} existe, mas não há nenhum "
                "instrumento cadastrado nela no momento."
            )
        return out

    def find_product(self, name_or_id: str | int) -> Product | None:
        if isinstance(name_or_id, int) or str(name_or_id).strip().isdigit():
            return self.products.get(int(name_or_id))
        best = max(self.products.values(), key=lambda p: self._score(p, str(name_or_id)), default=None)
        if best is None or self._score(best, str(name_or_id)) == 0:
            return None
        return best

    def alternatives(self, product: Product, n: int = 3) -> list[dict]:
        pool = [p for p in self.products.values()
                if p.category_id == product.category_id and p.sellable and p.id != product.id]
        pool.sort(key=lambda p: abs(p.current_price - product.current_price))
        return [p.to_summary() for p in pool[:n]]

    def product_details(self, name_or_id: str | int) -> dict:
        p = self.find_product(name_or_id)
        if p is None:
            return {"found": False, "note": f"Nenhum produto corresponde a '{name_or_id}'."}
        out = {"found": True, **p.to_detail()}
        if not p.sellable:
            out["similar_available"] = self.alternatives(p)
        return out

    def active_promotions(self) -> list[dict]:
        promos = [p for p in self.products.values() if p.promo_percent]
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
        return {"found": bool(orders), "customer_first_name": customer.name.split()[0],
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
