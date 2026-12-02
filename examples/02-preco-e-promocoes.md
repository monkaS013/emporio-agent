# Price lookup, an expired promotion and an active one

- Simulated store time: `2026-12-02T15:40` (America/Campo_Grande)
- Model: `gemini-3.5-flash-lite`

---

**Cliente:** Quanto custa o Takamine GD20?

<details><summary>Tools called</summary>

- `get_product_details({"product": "Takamine GD20"})`

</details>

**Duda:** O violão Takamine GD20 Dreadnought Natural custa *R$ 2.199,00*. 

Se você pagar no PIX, tem 5% de desconto e sai por *R$ 2.089,05*, ou você também pode parcelar em até 12x de *R$ 183,25* sem juros (ou conforme as condições da loja). Temos ele disponível em estoque por aqui! 😊

**Cliente:** Vi que ele tava na Black Friday, ainda tem o desconto?

<details><summary>Tools called</summary>

- `list_active_promotions({})`

</details>

**Duda:** A Black Friday já encerrou, então aquele preço promocional não está mais ativo por aqui. No momento, o Takamine GD20 está com o valor normal de R$ 2.199,00 (ou R$ 2.089,05 no PIX). 

Mas se estiver procurando opções em oferta, temos outros violões com desconto rolando, como o Crafter HT-100 Folk Aço Natural. Quer dar uma olhada nele? 😊

**Cliente:** E tem alguma promoção valendo agora em violão?

<details><summary>Tools called</summary>

- `search_products({"category": "Violões"})`
- `list_active_promotions({})`

</details>

**Duda:** Sim! No momento, temos dois violões em promoção por aqui:

- *Crafter HT-100 Folk Aço Natural*: de R$ 2.399,00 por **R$ 1.967,18** (18% de desconto) - *últimas 3 unidades!*
- *Taylor 110e Dreadnought Natural*: de R$ 5.999,00 por **R$ 5.519,08** (8% de desconto)

Se quiser saber mais sobre algum deles, é só falar! 😊
