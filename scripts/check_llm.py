"""Sanity check: is the LLM key configured and which models does it see?

Never prints the key itself.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

key = os.getenv("LLM_API_KEY") or os.getenv("GEMINI_API_KEY")
if not key:
    sys.exit("No key found: set GEMINI_API_KEY (or LLM_API_KEY) in .env")
base = os.getenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/")
print(f"key present ({len(key)} chars), base_url={base}")
client = OpenAI(api_key=key, base_url=base)
names = sorted(m.id for m in client.models.list())
print(f"{len(names)} models visible")
for n in names:
    if "flash" in n or "pro" in n:
        print(" ", n)
