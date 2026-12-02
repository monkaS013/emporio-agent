"""Probe which models accept a tool call on the current key (free tier check)."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
client = OpenAI(
    api_key=os.getenv("LLM_API_KEY") or os.getenv("GEMINI_API_KEY"),
    base_url=os.getenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
)
tool = {
    "type": "function",
    "function": {
        "name": "get_price",
        "description": "Get the price of a product",
        "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
    },
}
for model in sys.argv[1:]:
    t = time.time()
    try:
        r = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "Quanto custa o Takamine GD20?"}],
            tools=[tool],
            **({"reasoning_effort": os.environ["EFFORT"]} if os.getenv("EFFORT") else {}),
        )
        calls = r.choices[0].message.tool_calls or []
        print(model, "OK", f"{time.time()-t:.1f}s", [c.function.name + c.function.arguments for c in calls])
    except Exception as e:  # noqa: BLE001 - probe script
        print(model, "FAIL", type(e).__name__, str(e)[:160])
