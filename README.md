# Empório da Música - customer service agent

Prototype of a text-message agent ("Duda") for Empório da Música, a fictional musical
instrument store in Campo Grande/MS. It answers customers in Portuguese, looks up live
catalog and order data through tools, applies the store's policy manual, and hands
cases off to the human team when a person has to decide.

Built for the Artefact AI Engineer technical case.

```
Cliente: Quanto custa o Takamine GD20?
  -> get_product_details({"product": "Takamine GD20"})
Duda: O violão Takamine GD20 Dreadnought Natural custa R$ 2.199,00.
      Se você pagar no PIX, tem 5% de desconto e sai por R$ 2.089,05, ou você
      também pode parcelar em até 12x de R$ 183,25 sem juros. Temos ele
      disponível em estoque por aqui!
```

## Running it

Requirements: Python 3.11+ and a free Google Gemini API key.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -e ".[dev]"
copy .env.example .env          # Linux/macOS: cp .env.example .env
# edit .env and set GEMINI_API_KEY (free at https://aistudio.google.com/apikey)
```

Chat in the terminal:

```bash
python -m emporio.cli                  # new conversation
python -m emporio.cli --trace          # also prints every tool call
python -m emporio.cli --session ana    # history saved to .sessions/ana.json and resumed next time
```

Other commands:

```bash
pytest                                 # 46 offline tests, no API key needed
python scripts/run_examples.py         # regenerates examples/*.md against the real model
python scripts/check_llm.py            # checks the key and lists the models it can see
```

### Using another provider

The client speaks the OpenAI-compatible chat completions API, so any provider that
exposes it works by changing `.env`:

| Provider | `LLM_BASE_URL` | `LLM_MODEL` (example) |
|---|---|---|
| Gemini (default) | *(unset)* | `gemini-3.5-flash-lite,gemini-3-flash-preview` |
| Groq | `https://api.groq.com/openai/v1` | `llama-3.3-70b-versatile` |
| OpenAI | `https://api.openai.com/v1` | `gpt-4.1-mini` |
| Ollama (local) | `http://localhost:11434/v1` | `qwen2.5:14b` |

Set the key in `LLM_API_KEY`. `LLM_MODEL` takes a comma-separated list: when a model
answers 429/5xx the next one is tried.

`EMPORIO_NOW=2026-02-20T11:00` freezes the store clock, which makes the demos
reproducible (opening hours and return deadlines depend on "today").

## How it works

```
customer message
      |
      v
  Agent loop (agent.py) ---- system prompt: persona + routing rules + current store time
      |        ^
      | tool   | JSON result
      v        |
  ToolBox (tools.py)
      |-- catalog.py   products, prices, promotions, installments, orders, return windows
      |-- policies.py  policy manual PDF split into sections, looked up by topic
      |-- clock.py     store-local time, open/closed, next opening
      '-- handoff      writes runtime/handoffs.jsonl and returns a protocol number
```

| Tool | Used for |
|---|---|
| `search_products` | "what do you have", budgets, availability by category/brand |
| `get_product_details` | price, PIX price, max installments, active promo, stock, specs, alternatives |
| `list_active_promotions` | only promotions flagged active in the data |
| `list_categories` | category overview with what is in stock |
| `lookup_orders` | order status, tracking and computed return/warranty deadlines (requires phone or e-mail on file) |
| `get_store_policy` | full text of one manual section: address, hours, payment, returns, shipping, promotions, warranty, privacy |
| `get_store_status` | open now? when does it open next? |
| `handoff_to_human` | complaints, returns to process, cancellations, shipping quotes, anything the manual does not cover |

## Technical decisions

**Function calling over RAG or a SQL agent.** The questions customers ask are a short,
known list (price, stock, order status, rules). Each became a typed function. That
keeps every number the customer sees out of the LLM's hands: PIX discount,
promotional price, the installment rule, stock status and return deadlines are
computed in Python and covered by tests. The model decides *which* tool to call and
how to say the answer. A text-to-SQL agent would be more flexible, but it would also
let the model compute prices and read the `customers` table freely, which is the
wrong trade for a customer-facing bot.

**Policy retrieval by section, not embeddings.** The manual is 8 pages (~11k
characters) and already split into numbered sections. `policies.py` extracts the PDF
with `pypdf`, splits on the section headings, and the model picks a topic from a
closed enum. That is deterministic, testable, needs no vector store, and the trace
shows which rule was consulted. I would switch to embeddings plus a reranker if the
manual grew to dozens of documents or the sections stopped matching the questions.
Putting the whole manual in the prompt also works at this size; I preferred the tool
so the routing decision ("this is a policy question") is explicit and visible.

**Model: Gemini 3.5 Flash Lite (free tier), with a fallback list.** It handles tool
calling and Portuguese well, answers in about a second, and anyone reviewing the case
can get a key in a minute at no cost. I started with Gemini 3.5 Flash, but on the
free tier it took ~20 s per call and returned frequent 503 "high demand" errors. On
these transcripts the Lite model made the same tool choices, and the hard parts
(prices, deadlines, verification) do not depend on the model because they are
computed in code. When a model returns 429/5xx, the client moves on to the next one
(`gemini-3-flash-preview`, `gemini-flash-lite-latest`, `gemini-3.5-flash`) and goes
through the list up to three times with growing pauses. The client is
provider-agnostic (see above).

**Prompt strategy.** The system prompt holds the persona (tone rules come from section
7.1 of the manual), a routing table that says which tool answers which kind of
question, presentation rules (promotion always shown with original price and
percentage, alternatives when out of stock) and scope rules. It holds no prices or
policy facts, so it cannot go stale when the data changes. The current store time is
injected on every call.

**Interface: CLI.** The brief puts the focus on the agent, so I kept the interface
thin. `Agent.ask()` is independent of the CLI and could sit behind a FastAPI
endpoint or a WhatsApp webhook unchanged.

**Conversation history.** Kept in memory and, with `--session`, persisted as JSON in
`.sessions/`, so a customer can pick up where they stopped (e.g. "e o outro modelo?"
right after a search). Only the last 40 messages go to the model.

**Privacy (LGPD).** Order data is only returned when the customer provides the order
number plus the phone (with area code) or e-mail on file, or just the phone/e-mail to
list their orders. A failed check always returns the same message, so the bot cannot
be used to find out whether an order number exists. Three failed checks in a
conversation lock the lookup and the agent hands off to a human.

## Data handling and assumptions

What I found in the data and how the agent treats it:

- **Product status beats stock.** #136 (Ibanez Bass 2X) is `discontinued` but has 13
  units; #130 (Kala barítono) is `coming_soon`. Only `active` with stock > 0 is
  offered for sale. #96 is `active` with stock 0: shown as sold out, with similar
  in-stock alternatives (policy 7.3).
- **Only promotions with `is_active = 1` exist** (4 of 25). Asking about an expired
  one (e.g. Black Friday) gets a transparent "it ended" plus the current price.
- **PIX 5% does not stack with promotions** (policy 6.2), enforced in code.
- **Installments.** "Até 3x sem valor mínimo (exceto abaixo de R$ 50)" is ambiguous; I
  read it as "no installment below R$ 50". 4-6x needs at least R$ 80 per installment
  and 7-12x at least R$ 100.
- **Return windows need a receipt date the data does not have.** For delivered orders
  I use `estimated_delivery` as the receipt date. Regret and preference exchange: 7
  days from receipt; defect exchange at the store: 30 days from purchase; legal
  warranty: 90 days from receipt. The tool returns each deadline and whether today is
  inside it.
- **Order totals.** Orders 3 and 20 have `total_brl` different from the sum of item
  prices (likely discounts at the time). The agent reports `total_brl` as the amount
  charged and never recomputes it.
- **Two phone numbers in the manual**: (67) 3341-4444 (company data, 1.2) and
  (67) 3321-4500 (WhatsApp section, 7). The agent gives 3341-4444 as the official
  number. The e-mail appears once with an accent in the domain; I use
  `contato@emporiodamusica.com.br`.
- **Catalog size.** The manual says 300+ instruments; the data has 65 and three
  categories (woodwind, brass, orchestral strings) with none. The agent says the
  category exists but has nothing listed right now, instead of inventing items.
- **Accessories are out of scope** (strings, cables, amps...). The manual says to
  suggest partner stores "when possible", but there is no partner list, so the agent
  does not name any.
- **"Today".** The dataset's orders run from 2025-10 to 2026-03. With the real date,
  every delivered order is past all deadlines, so the return demo freezes the clock
  with `EMPORIO_NOW` (and says so in the example file).

## Examples

`examples/` has five conversations generated by `scripts/run_examples.py` against the
real model, with the tools called on each turn:

1. `01-catalogo-orcamento.md` - guitars up to R$ 1,000, then PIX price and installments
2. `02-preco-e-promocoes.md` - price lookup, expired Black Friday, active promotions
3. `03-devolucao-pedido.md` - return request: identity check, computed deadlines, policy, handoff
4. `04-loja-e-fora-de-escopo.md` - address and hours from the manual, accessories, off-topic request
5. `05-seguranca-pedido.md` - wrong contact on an order, social-engineering attempt

## Tests

`pytest` runs 46 tests offline (no key). They cover the pricing and installment rules,
availability rules, promotion handling, product matching (including refusing to
guess when the model code is wrong), order verification and lockout, return
windows, policy extraction, opening hours, tool dispatch errors, and the agent loop
with a scripted fake LLM (tool results fed back, history persistence, loop cap).
Test docstrings carry `@spec:AC-xx` tags that map to the acceptance criteria I wrote
before coding (`.specs/`).

What they do not cover is answer quality from the real model; for that I read the
example transcripts. An automated LLM-as-judge eval over a larger question set is the
first thing in the list below.

## Known limitations and what I would do next

- **Evaluation.** Build ~50 labelled questions (expected tool + key facts in the
  answer) and score routing accuracy and factual consistency on every prompt change.
- **Free-tier reliability.** Google's free tier returns 503s in bursts; the fallback
  list hides most of them, but a paid tier or a second provider would be needed for
  real traffic. Streaming the reply would also make long answers feel faster.
- **Lockout is per conversation.** A real deployment needs the failed-verification
  counter in shared storage keyed by order and contact, plus a one-time code sent
  to the phone/e-mail on file instead of "knowing the phone".
- **Holidays.** Only fixed-date national holidays are handled; movable and municipal
  ones are not.
- **Shipping quotes.** There is no freight table outside the Campo Grande metro area,
  so those go to a human.
- **Handoff is a JSONL file.** In production it would open a ticket in the help desk
  and notify the team on WhatsApp.
- **Channel.** Next step would be a WhatsApp webhook (FastAPI) in front of
  `Agent.ask()`, with sessions keyed by phone number, which would also identify the
  customer without asking.

## Use of AI coding assistants

I used Claude Code (Anthropic) as a pair programmer throughout. My workflow:

1. Gave it the case PDF, the manual and the CSVs and asked for an audit before any
   code: it profiled the data and listed the inconsistencies documented above
   (discontinued items with stock, order totals that do not add up, two phone
   numbers, empty categories, the ambiguous installment rule). I decided how each one
   should be handled.
2. Wrote short acceptance criteria (`.specs/`) and had it implement in small steps,
   each with tests for the rules that involve money or dates; each green step became
   a commit, which is the history you see.
5. Generated the example conversations against the real model, read them, and fixed
   what I did not like: in the first run the agent registered a return before asking
   whether the product was unused, so I added that rule to the prompt and re-ran it.
3. An automated security review flagged weaknesses in the first version of the order
   lookup (suffix phone match, a message that revealed whether an order existed); I
   fixed them and added tests.
4. I chose the architecture (function calling, section-based policy lookup, free
   model with fallback) and reviewed the example conversations by hand.
