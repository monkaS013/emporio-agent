"""Tool-calling agent loop with persistent conversation history."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .grounding import promises_lookup, ungrounded_prices
from .prompts import build_system_prompt, looks_english
from .tools import ToolBox

MAX_STEPS = 8          # tool rounds per customer message
MAX_HISTORY = 40       # messages kept (older ones are dropped, oldest first)
SESSIONS_DIR = Path(__file__).resolve().parents[2] / ".sessions"
FALLBACK_REPLY = ("Desculpe, tive um problema para consultar o sistema agora. "
                  "Pode tentar de novo em instantes? Se preferir, a equipe atende no (67) 3341-4444.")
UNGROUNDED_REPLY = ("Quero te passar valores certinhos e não consegui confirmar esse valor no "
                    "sistema agora. Pode me dizer o modelo exato (e a quantidade, se for mais de um)? "
                    "Se preferir, a equipe atende no (67) 3341-4444.")
UNGROUNDED_REPLY_EN = ("I want to give you exact prices and could not confirm that value in the "
                       "system right now. Could you tell me the exact model (and how many, if more "
                       "than one)? You can also reach the team at +55 (67) 3341-4444.")
INTERNAL = "_internal"  # marks messages that live only inside one turn


@dataclass
class ToolTrace:
    name: str
    arguments: dict
    result: dict


@dataclass
class Turn:
    reply: str
    tools: list[ToolTrace] = field(default_factory=list)
    model: str | None = None
    grounding_retries: int = 0


def _to_dict(message) -> dict:
    """Assistant message -> dict we can send back. Keeps provider extras such as
    Gemini's thought signatures on tool calls, which multi-step calls require."""
    data = message.model_dump(exclude_none=True) if hasattr(message, "model_dump") else dict(message)
    data["role"] = "assistant"
    return data


class Agent:
    def __init__(self, llm, toolbox: ToolBox | None = None, session_id: str | None = None,
                 sessions_dir: Path = SESSIONS_DIR):
        self.llm = llm
        self.toolbox = toolbox or ToolBox()
        self.session_id = session_id
        self.sessions_dir = sessions_dir
        self.history: list[dict] = self._load()

    # --- persistence -----------------------------------------------------
    @property
    def _path(self) -> Path | None:
        return self.sessions_dir / f"{self.session_id}.json" if self.session_id else None

    def _load(self) -> list[dict]:
        if self._path and self._path.exists():
            return json.loads(self._path.read_text(encoding="utf-8"))
        return []

    def _save(self) -> None:
        if self._path:
            self.sessions_dir.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self.history, ensure_ascii=False, indent=1), encoding="utf-8")

    def _trimmed_history(self) -> list[dict]:
        """Last ~MAX_HISTORY messages, always starting at a user message so a
        tool exchange is never cut in half. If a single turn is longer than the
        cap, keep that whole turn rather than send no user message at all."""
        start = max(0, len(self.history) - MAX_HISTORY)
        while start > 0 and self.history[start].get("role") != "user":
            start -= 1
        return self.history[start:]

    # --- main loop -------------------------------------------------------
    def ask(self, user_message: str) -> Turn:
        self.history.append({"role": "user", "content": user_message})
        turn = Turn(reply="")
        try:
            for _ in range(MAX_STEPS):
                system = build_system_prompt(self.toolbox.catalog, user_message)
                messages = [{"role": "system", "content": system},
                            *({k: v for k, v in m.items() if k != INTERNAL} for m in self._trimmed_history())]
                msg = self.llm.complete(messages, self.toolbox.schemas)
                turn.model = getattr(self.llm, "last_model", None)
                calls = msg.tool_calls or []
                if not calls and not (msg.content or "").strip():
                    break  # empty answer: do not store it; fallback below
                if not calls:
                    reply = (msg.content or "").strip()
                    bad = ungrounded_prices(reply, [m for m in self.history if not m.get(INTERNAL)])
                    promised = not turn.tools and promises_lookup(reply)
                    if (bad or promised) and turn.grounding_retries == 0:
                        # Send it back once, then drop both messages from the
                        # stored history.
                        turn.grounding_retries += 1
                        problem = (f"cita valores que nenhuma ferramenta retornou: {sorted(bad)}" if bad else
                                   "promete consultar algo, mas nenhuma ferramenta foi chamada")
                        self.history += [
                            {"role": "assistant", "content": reply, INTERNAL: True},
                            {"role": "user", INTERNAL: True, "content": (
                                f"[verificação automática do sistema, não é o cliente] Sua resposta {problem}. "
                                "Consulte as ferramentas agora e responda de novo usando só dados "
                                "retornados por elas.")},
                        ]
                        continue
                    if bad:
                        reply = UNGROUNDED_REPLY_EN if looks_english(user_message) else UNGROUNDED_REPLY
                    elif promised:
                        reply = FALLBACK_REPLY  # still promising a lookup it never made
                    self.history.append({"role": "assistant", "content": reply})
                    turn.reply = reply
                    break
                self.history.append(_to_dict(msg))
                for call in calls:
                    result = self.toolbox.call(call.function.name, call.function.arguments)
                    try:
                        args = json.loads(call.function.arguments or "{}")
                    except json.JSONDecodeError:
                        args = {"_raw": call.function.arguments}
                    turn.tools.append(ToolTrace(call.function.name, args, result))
                    self.history.append({
                        "role": "tool",
                        "tool_call_id": call.id,
                        "name": call.function.name,
                        "content": json.dumps(result, ensure_ascii=False),
                    })
            else:
                turn.reply = FALLBACK_REPLY
                self.history.append({"role": "assistant", "content": FALLBACK_REPLY})
        except Exception:  # provider down, quota exhausted: save a consistent history, let the caller report it
            turn.reply = FALLBACK_REPLY
            self.history = [m for m in self.history if not m.get(INTERNAL)]
            self.history.append({"role": "assistant", "content": FALLBACK_REPLY})
            self._save()
            raise
        if not turn.reply:
            turn.reply = FALLBACK_REPLY
            self.history.append({"role": "assistant", "content": FALLBACK_REPLY})
        self.history = [m for m in self.history if not m.get(INTERNAL)]
        self._save()
        return turn
