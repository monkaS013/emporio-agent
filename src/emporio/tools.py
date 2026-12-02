"""Tools exposed to the LLM: JSON schemas + dispatch.

Each tool returns plain JSON. Errors come back as {"error": ...} instead of
raising, so the model can recover (ask the customer, try another tool).
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Callable

from . import clock
from .catalog import Catalog
from .policies import TOPICS, get_policy

RUNTIME_DIR = Path(__file__).resolve().parents[2] / "runtime"


def _fn(name: str, description: str, properties: dict, required: list[str] | None = None) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required or []},
        },
    }


def build_schemas(catalog: Catalog) -> list[dict]:
    categories = list(catalog.categories.values())
    return [
        _fn(
            "search_products",
            "Busca instrumentos no catálogo (estoque e preços atuais). Use para perguntas de "
            "disponibilidade, opções dentro de um orçamento ou 'vocês têm X?'. Por padrão só "
            "retorna itens à venda.",
            {
                "query": {"type": "string", "description": "Marca, modelo ou característica (ex.: 'Yamaha', 'elétrico', '7 cordas'). Omitir para listar a categoria."},
                "category": {"type": "string", "enum": categories},
                "min_price": {"type": "number", "description": "Preço mínimo em R$ (preço atual, já com promoção)."},
                "max_price": {"type": "number", "description": "Preço máximo em R$ (preço atual, já com promoção)."},
                "include_unavailable": {"type": "boolean", "description": "Incluir esgotados, descontinuados e lançamentos futuros."},
            },
        ),
        _fn(
            "get_product_details",
            "Detalhes de UM produto: preço, preço no PIX, parcelamento máximo, promoção vigente, "
            "estoque, especificações e alternativas se indisponível. Use para 'quanto custa X?'.",
            {"product": {"type": "string", "description": "Nome/modelo do produto ou o product_id."}},
            ["product"],
        ),
        _fn("list_active_promotions", "Promoções vigentes agora (somente as ativas no sistema).", {}),
        _fn("list_categories", "Categorias da loja com quantidade de itens disponíveis e faixa de preço.", {}),
        _fn(
            "lookup_orders",
            "Status, rastreio e prazos de devolução/garantia de pedidos. EXIGE o telefone ou "
            "e-mail do cadastro do cliente (verificação de identidade, LGPD). Sem order_id, "
            "lista os pedidos desse cliente.",
            {
                "contact": {"type": "string", "description": "Telefone ou e-mail informado pelo cliente."},
                "order_id": {"type": "integer", "description": "Número do pedido, se o cliente informou."},
            },
            ["contact"],
        ),
        _fn(
            "get_store_policy",
            "Texto oficial do manual de políticas da loja para um tópico. Consulte ANTES de "
            "responder sobre endereço/contato, horário, pagamento, parcelamento, trocas, "
            "devoluções, frete, promoções, garantia ou privacidade.",
            {"topic": {"type": "string", "enum": list(TOPICS)}},
            ["topic"],
        ),
        _fn("get_store_status", "Data/hora atual na loja e se ela está aberta agora; próxima abertura.", {}),
        _fn(
            "handoff_to_human",
            "Registra um atendimento para a equipe humana (reclamação, pedido de devolução/troca "
            "a efetivar, cancelamento, frete especial, dúvida que a política não cobre). Retorna "
            "um protocolo.",
            {
                "reason": {"type": "string", "enum": ["reclamacao", "devolucao_troca", "cancelamento", "frete_cotacao", "duvida_sem_politica", "outro"]},
                "summary": {"type": "string", "description": "Resumo objetivo do caso para o atendente."},
                "customer_contact": {"type": "string"},
                "order_id": {"type": "integer"},
            },
            ["reason", "summary"],
        ),
    ]


class ToolBox:
    def __init__(self, catalog: Catalog | None = None, runtime_dir: Path = RUNTIME_DIR):
        self.catalog = catalog or Catalog()
        self.runtime_dir = runtime_dir
        self.failed_verifications = 0
        self.schemas = build_schemas(self.catalog)
        self._handlers: dict[str, Callable[..., Any]] = {
            "search_products": self._search_products,
            "get_product_details": lambda product: self.catalog.product_details(product),
            "list_active_promotions": lambda: {"promotions": self.catalog.active_promotions()},
            "list_categories": lambda: {"categories": self.catalog.list_categories()},
            "lookup_orders": self._lookup_orders,
            "get_store_policy": lambda topic: get_policy(topic),
            "get_store_status": lambda: clock.store_status(),
            "handoff_to_human": self._handoff,
        }

    def call(self, name: str, arguments: str | dict) -> dict:
        handler = self._handlers.get(name)
        if handler is None:
            return {"error": f"Ferramenta desconhecida: {name}"}
        try:
            args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments or {})
        except json.JSONDecodeError:
            return {"error": "Argumentos inválidos (JSON malformado)."}
        if not isinstance(args, dict):
            return {"error": "Argumentos devem ser um objeto JSON."}
        args = {k: v for k, v in args.items() if v is not None}
        try:
            return handler(**args)
        except (TypeError, ValueError, AttributeError, KeyError) as exc:
            # Bad arguments from the model (order_id="abc", contact=123...). Every
            # tool call must get a response, or the conversation history breaks.
            return {"error": f"Parâmetros inválidos para {name}: {exc}"}

    def _search_products(self, query=None, category=None, min_price=None, max_price=None,
                         include_unavailable=False):
        return self.catalog.search_products(
            query=query, category=category, min_price=min_price, max_price=max_price,
            only_available=not include_unavailable,
        )

    MAX_FAILED_VERIFICATIONS = 3

    def _lookup_orders(self, contact: str, order_id: int | None = None):
        # One ToolBox per conversation, so this caps guessing within a session.
        if self.failed_verifications >= self.MAX_FAILED_VERIFICATIONS:
            return {"found": False, "locked": True,
                    "note": "Muitas tentativas sem sucesso. Encaminhe o cliente para a equipe "
                            "humana (handoff_to_human) em vez de tentar de novo."}
        result = self.catalog.lookup_orders(str(contact), int(order_id) if order_id is not None else None,
                                            clock.now().date())
        if result.get("verification_failed"):
            self.failed_verifications += 1
        return result

    def _handoff(self, reason: str, summary: str, customer_contact: str | None = None,
                 order_id: int | None = None):
        protocol = f"EM-{clock.now():%Y%m%d}-{uuid.uuid4().hex[:6].upper()}"
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        record = {"protocol": protocol, "created_at": clock.now().isoformat(timespec="seconds"),
                  "reason": reason, "summary": summary, "customer_contact": customer_contact,
                  "order_id": order_id}
        with open(self.runtime_dir / "handoffs.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        return {"protocol": protocol, "sla": "retorno da equipe em até 24 horas úteis"}
