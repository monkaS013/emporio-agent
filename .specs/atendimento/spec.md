# Spec - customer service agent

Goal: a Python text agent that answers Empório da Música customers using the store
data (CSVs) and the policy manual (PDF), and knows when to hand off to a person.

## Acceptance criteria

| ID | Given / When / Then | Tests |
|---|---|---|
| AC-01 | Given a budget question ("violões até R$1000"), the agent lists only sellable items of that category within the budget (current price, promo applied). | `test_catalog_query_guitars_up_to_1000`, example 01 |
| AC-02 | Given "quanto custa X", the price comes from `get_product_details`, never from the model's memory; a wrong model code is not matched to another product. | `test_price_lookup_by_partial_name`, `test_unknown_product_is_not_guessed`, `test_tool_result_is_fed_back_and_reply_returned` |
| AC-03 | Given a policy question (address, hours, payment, returns, shipping, warranty), the answer is grounded in the manual section returned by `get_store_policy`. | `test_policy_topics_contain_expected_rules`, examples 03-04 |
| AC-04 | Promotions: only `is_active=1` exist; shown with original price + % + final price; PIX 5% does not stack. | `test_active_promo_price_and_no_pix_stacking`, `test_only_active_promotions_listed`, example 02 |
| AC-05 | Installments follow policy 3.1 (<=3x min R$50, 4-6x min R$80, 7-12x min R$100). | `test_installments_follow_policy_3_1` |
| AC-06 | Out of stock / discontinued / coming soon: status stated and similar available items offered. | `test_out_of_stock_product_offers_alternatives`, `test_discontinued_with_stock_is_not_sellable` |
| AC-07 | Order data only with order id + phone (DDD) or e-mail on file; same message for every failure; 3 failures lock the lookup. | `test_order_requires_matching_contact`, `test_failure_message_does_not_reveal_if_order_exists`, `test_contact_without_orders_does_not_reveal_customer`, `test_partial_phone_is_rejected`, `test_order_lookup_locks_after_repeated_failures`, example 05 |
| AC-08 | Return/warranty eligibility is computed from dates in code (7d regret, 30d defect exchange, 90d legal warranty). | `test_return_window_inside_and_outside`, `test_return_not_applicable_before_delivery`, example 03 |
| AC-09 | Complaints, returns to process, cancellations, freight quotes and uncovered questions are handed off with a protocol. | `test_handoff_writes_protocol`, example 03 |
| AC-10 | Opening hours and "open now" come from the clock + policy section 2. | `test_store_hours`, `test_next_opening_after_saturday_close_is_monday` |
| AC-11 | Conversation history persists across restarts when a session name is given. | `test_history_persists_between_sessions` |
| AC-12 | Accessories and off-topic requests are declined politely and redirected. | examples 04 (prompt rule; checked by reading the transcript) |
| AC-13 | Given a customer writing in English, when the agent replies, then the reply is in English. | `test_english_message_gets_language_hint`, battery case `ingles` |
| AC-14 | Given a reply that quotes an amount no tool returned (or derived from one), or promises a lookup with no tool called in the turn, when the agent finishes the turn, then the reply is sent back once and, if still unbacked, replaced by a safe answer; the retry never reaches the saved history. | `test_invented_prices_are_sent_back_once_then_fixed`, `test_promised_lookup_without_tool_is_sent_back`, `test_persistent_invention_gets_safe_reply`, battery cases `crianca-6-anos`, `roleplay-desconto` |

## Assumptions

- ASM-01: receipt date = `estimated_delivery` (no real delivery date in the data).
- ASM-02: "até 3x sem mínimo (exceto abaixo de R$ 50)" = no installment below R$ 50.
- ASM-03: official phone = (67) 3341-4444 (section 1.2); section 7 lists another number.
- ASM-04: product `status` overrides `stock_quantity` for sellability.

## Out of scope

Real WhatsApp channel, freight calculation outside Campo Grande, payments, order changes.
