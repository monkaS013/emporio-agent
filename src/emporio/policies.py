"""Store policy manual: PDF -> sections the agent can look up by topic.

The manual is short (8 pages, ~11k characters) and already organised in
numbered sections, so retrieval is by section rather than by embeddings: the
model picks a topic from a closed list and gets the full section text. That is
deterministic, easy to test and leaves a visible trace of *which* rule was
consulted. See README, "Retrieval".
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from pypdf import PdfReader

from .catalog import DATA_DIR

PDF_PATH = DATA_DIR / "políticas_da_loja.pdf"

# topic key -> manual section numbers
TOPICS = {
    "sobre_a_loja": [1],
    "horario": [2],
    "pagamento": [3],
    "trocas_devolucoes": [4],
    "frete_entrega": [5],
    "promocoes": [6],
    "atendimento": [7],
    "garantia": [8],
    "privacidade": [9],
}

_NOISE = re.compile(r"^(Empório da Música Manual de Políticas e Procedimentos|Página \d+)\s*$")
_SECTION = re.compile(r"^(\d{1,2})\. (\S.*)$")


@lru_cache(maxsize=1)
def load_sections(pdf_path: Path = PDF_PATH) -> dict[int, str]:
    reader = PdfReader(str(pdf_path))
    lines: list[str] = []
    for page in reader.pages[1:]:  # page 1 is the cover
        for line in (page.extract_text() or "").splitlines():
            line = line.rstrip()
            if line.strip() and not _NOISE.match(line.strip()):
                lines.append(line.strip())
    sections: dict[int, list[str]] = {}
    current = None
    for line in lines:
        m = _SECTION.match(line)
        if m and int(m.group(1)) == (current or 0) + 1:
            current = int(m.group(1))
            sections[current] = [f"## {current}. {m.group(2)}"]
        elif current is not None:
            sections[current].append(line)
    return {n: "\n".join(body) for n, body in sections.items()}


def get_policy(topic: str) -> dict:
    if topic not in TOPICS:
        return {"error": f"Tópico desconhecido: {topic}", "topics": list(TOPICS)}
    sections = load_sections()
    text = "\n\n".join(sections[n] for n in TOPICS[topic] if n in sections)
    return {"topic": topic, "source": "Manual de Políticas v2.1 (jun/2025)", "text": text}
