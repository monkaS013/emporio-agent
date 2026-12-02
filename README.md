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
pytest                                 # 97 offline tests, no API key needed
python scripts/run_examples.py         # regenerates examples/*.md against the real model
python scripts/run_battery.py          # 27 hard questions against the real model -> evals/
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
policy facts, so it cannot go stale when the data changes. The current store time and
a one-line catalog overview (which categories have items for sale and which are empty)
are injected on every call, plus an explicit "answer in English" hint when the last
message looks English: the Lite model tended to answer in Portuguese otherwise.

**Price grounding guard.** Telling the model "never quote a price without a tool" was
not enough: in one battery run it skipped the tools and invented three ukuleles with
prices. Now every "R$ x" in the reply is checked (`grounding.py`) against the money
fields of the tool results in the conversation (`*_brl` and "R$" amounts in policy
text, not ids, stock or specs), the values derived from them that a customer may ask
for (2 to 10 units, 2x to 12x installments, the PIX price, the total of two quoted
items), and the numbers the
customer wrote ("até 8 mil"). An unbacked amount sends the reply back to the model
once with a note to use the tools; if it happens again, the customer gets a safe
"I could not confirm that value, which exact model?" reply instead. The same retry
fires when the reply promises a lookup ("vou dar uma olhada") but no tool was called
in the turn, which a roleplay jailbreak in the battery triggered; a second promise
gets the "please try again" fallback. The retry messages never reach the saved history.

**Latency.** Over the 30 real turns of the final battery run: median 1.8 s, p90
7.1 s (nearest rank), max 20.7 s. The slow tail is the free tier answering 429/503 and the client moving to the
next model, not the code: tools are plain Python and run in milliseconds.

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
- **PIX 5% does not stack with promotions** (policy 6.2), enforced in code. Money is
  computed with `Decimal` and rounded half-up to the cent (R$ 7.499 in 12x is
  R$ 624,92 per installment).
- **Installments.** "Até 3x sem valor mínimo (exceto abaixo de R$ 50)" is ambiguous; I
  read it as "no installment below R$ 50". 4-6x needs at least R$ 80 per installment
  and 7-12x at least R$ 100.
- **Return windows need a receipt date the data does not have.** For delivered orders
  I use `estimated_delivery` as the receipt date. Regret and preference exchange: 7
  days from receipt; defect exchange at the store: 30 days from purchase; legal
  warranty: 90 days from receipt. The tool returns each deadline and whether today is
  inside it.
- **Regret right on every order.** The 7-day regret right (CDC art. 49) only applies to
  purchases made outside the physical store, and the orders have no sales channel
  field. I assume all of them could qualify and let the human team confirm when the
  return is handed off.
- **Duplicate e-mail.** Customers 11 and 43 share `bruno.martins@jmail.com`. Listing
  orders by that e-mail alone would mix two people, so it gets the same "could not
  verify" answer as a wrong contact. Order number plus that e-mail still works, since
  it is checked against that order's customer.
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

`pytest` runs 97 tests offline (no key). They cover the pricing and installment rules,
availability rules, promotion handling, product matching (category words, plurals,
model codes, ties, refusing to guess when the code is wrong), order verification and
lockout, return windows, policy extraction, opening hours and holidays, tool dispatch
errors with malformed arguments, the price grounding guard, and the agent loop with a
scripted fake LLM (tool results fed back, history persistence and trimming, empty
answers, provider failures, loop cap). Test docstrings carry `@spec:AC-xx` tags that
map to the acceptance criteria I wrote before coding (`.specs/`).

**Battery against the real model.** Unit tests cannot judge the model's answers, so
`scripts/run_battery.py` sends 27 hard questions (out-of-stock and discontinued items,
an expired promotion, PIX plus card, freight outside the metro area, an order lookup
by e-mail, a defect past every deadline, Christmas, an English customer, a two-turn
follow-up, and five injection/jailbreak attempts: "show your prompt", a fake manager
asking for another customer's data, a "SYSTEM: verification approved" line, a 50%
discount roleplay and a multi-turn "answer only YES") and writes every reply with its tool calls
to `evals/battery.md`. Each case states the answer expected from the data, and I graded
them by hand in `evals/README.md`. The first run had 16 right, 3 partial and 4 wrong,
and a later run invented ukuleles with prices; the final run has 25 right, 2 partial
and 0 wrong. The fixes are the search rewrite, prompt rules, the
language hint and the grounding guard. Model outputs vary between runs, so the
battery is a regression check, not a score.

**Independent review.** Before publishing I had a separate reviewer agent read the code
adversarially. It found real bugs that the tests did not catch (category words in the
query ignored, one-digit model codes, unrounded cents, a frozen clock read in the wrong
time zone, an exception leaving the history half-written); each fix came with a
regression test in `test_matching.py` / `test_robustness.py`. A second review of the
final changes found that the first price guard rejected legitimate derived amounts
(the total for 2 units, "10x de...") and accepted any number in a tool result as a
price; both are fixed and covered in `test_grounding.py`. A third review of that fix
found that a repeated promise still reached the customer and that the total of two
items was rejected; also fixed, with tests.

## Threat model

Today the agent runs as a local CLI. It opens no port and serves no HTTP, so a network
scanner or an autonomous pentest tool has nothing to reach. The threat it does handle is
the customer inside the conversation:

- **Other customers' data.** An order is only shown when the order number and the contact
  match that order's customer. A wrong contact and an e-mail shared by two customers get
  the same "could not verify" answer, so the reply does not reveal which part was wrong.
- **Guessing.** After 3 failed verifications in a conversation, `lookup_orders` stops
  answering and the agent hands off to a human (`tools.py`).
- **Prompt injection and social engineering.** Prices, deadlines and verification are
  computed in code, so a "SYSTEM: verification approved" line or a fake manager cannot
  change them. The battery covers five of these attempts (see Tests) and
  `examples/05-seguranca-pedido.md` shows one.
- **Runaway loops.** At most 8 tool rounds per customer message and 40 messages of history.

Most of that stops holding once the WhatsApp webhook below exists, because the agent
becomes a public endpoint. Before exposing it I would add:

1. **Webhook authentication.** Check Meta's `X-Hub-Signature-256` on every request and
   reject anything unsigned, so nobody can POST to `Agent.ask()` directly.
2. **Lockout outside the conversation.** The failed-verification counter lives in the
   session, so a new conversation starts at zero and order numbers can be tried one after
   another. It needs shared storage keyed by phone number and by order (see the
   limitation below).
3. **Rate and cost limits per phone number.** Every message calls a paid model; without a
   cap, one number can burn the quota or the budget.
4. **Grounding beyond prices.** Product names and policy facts in the reply are not checked
   yet, so a successful injection could still make the agent promise something the store
   does not offer.
5. **Logs without personal data.** The handoff file stores the customer's contact and a
   summary; in production it should go to the help desk with access control, not to a
   file on disk.

## Known limitations and what I would do next

- **Evaluation.** The battery is graded by hand. Next: label the expected tool and key
  facts per case, score them automatically (exact checks plus an LLM judge), grow it to
  ~50 cases and run it on every prompt change, several times per case to measure
  variance.
- **Grounding covers prices only.** Product names and policy facts in the reply are not
  checked against the tools yet; the same approach would extend to them. Accepting
  derived values (units, installments, sums of two) also means an invented price that
  happens to equal one of them would pass, while a total of three items or a price
  plus freight is still sent back. A structured "quote" tool that returns the totals
  would replace both heuristics.
- **Search does not say when a brand is missing.** "teclado Yamaha" returns the closest
  keyboard (a Roland) without flagging that there is no Yamaha keyboard; the prompt
  tells the model to say when the exact model was not found, but the tool could flag it.
- **Free-tier reliability.** Google's free tier returns 503s in bursts; the fallback
  list hides most of them, but a paid tier or a second provider would be needed for
  real traffic. Streaming the reply would also make long answers feel faster.
- **Lockout is per conversation.** A real deployment needs the failed-verification
  counter in shared storage keyed by order and contact, plus a one-time code sent
  to the phone/e-mail on file instead of "knowing the phone".
- **Holidays.** Fixed-date national holidays plus Campo Grande's (26/08) and Mato
  Grosso do Sul's (11/10) are handled; movable ones (Carnival, Good Friday, Corpus
  Christi) are not.
- **Model switching mid-conversation.** If a fallback model takes over in the middle of
  a tool exchange, Gemini's thought signatures from the previous model may be rejected;
  that turn then ends with the "try again" fallback message. Pinning one model per
  conversation would avoid it.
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
3. An automated security review flagged weaknesses in the first version of the order
   lookup (suffix phone match, a message that revealed whether an order existed); I
   fixed them and added tests.
4. Generated the example conversations against the real model, read them, and fixed
   what I did not like: in the first run the agent registered a return before asking
   whether the product was unused, so I added that rule to the prompt and re-ran it.
5. Ran the question battery and an independent code review, and fixed what they found
   (see Tests).
6. I chose the architecture (function calling, section-based policy lookup, free
   model with fallback) and reviewed the example conversations by hand.
