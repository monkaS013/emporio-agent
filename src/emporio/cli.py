"""Terminal chat with the agent.

    python -m emporio.cli                 # new conversation
    python -m emporio.cli --session ana   # resume/persist conversation "ana"
    python -m emporio.cli --trace         # also print the tool calls
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid

from .agent import FALLBACK_REPLY, Agent
from .llm import ChatClient, LLMConfig

GREETING = ("Oi! Eu sou a Duda, assistente virtual da Empório da Música 🎸 "
            "Posso ajudar com preços, estoque, pedidos e regras da loja. O que você procura?")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Empório da Música - agente de atendimento")
    parser.add_argument("--session", help="nome da sessão (histórico salvo em .sessions/)")
    parser.add_argument("--trace", action="store_true", help="mostra as ferramentas chamadas")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdin.reconfigure(encoding="utf-8")

    agent = Agent(ChatClient(LLMConfig.from_env()), session_id=args.session or uuid.uuid4().hex[:8])
    print(f"[sessão {agent.session_id} | modelos {', '.join(agent.llm.config.models)} | 'sair' encerra]\n")
    if not agent.history:
        print(f"Duda: {GREETING}\n")
    while True:
        try:
            text = input("Você: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if text.lower() in {"sair", "exit", "quit"}:
            break
        if not text:
            continue
        try:
            turn = agent.ask(text)
        except Exception as exc:  # noqa: BLE001
            print(f"Duda: {FALLBACK_REPLY}\n[erro: {exc}]\n")
            continue
        if args.trace:
            for t in turn.tools:
                print(f"  -> {t.name}({json.dumps(t.arguments, ensure_ascii=False)})")
        print(f"Duda: {turn.reply}\n")


if __name__ == "__main__":
    main()
