# Price lookup, an expired promotion and an active one

- Simulated store time: `2026-12-02T15:40` (America/Campo_Grande)
- Model: `gemini-3.5-flash-lite`

---

**Cliente:** Quanto custa o Takamine GD20?

<details><summary>Tools called</summary>

- `get_product_details({"product": "Takamine GD20"})`

</details>

**Duda:** O Takamine GD20 (modelo Dreadnought Natural) sai por R$ 2.199,00 à vista, ou em até 12x de R$ 183,25. 

Se preferir pagar no PIX, ele tem 5% de desconto e fica por R$ 2.089,05. Quer saber mais detalhes sobre ele?

**Cliente:** Vi que ele tava na Black Friday, ainda tem o desconto?

<details><summary>Tools called</summary>

- `list_active_promotions({})`

</details>

**Duda:** A campanha de Black Friday já foi encerrada, então aquela promoção específica não está mais ativa no sistema, viu? 

O Takamine GD20 está por R$ 2.199,00, mas a gente ainda tem o desconto de 5% para pagamentos no PIX. Se quiser ver outros violões que estão com desconto agora, é só me falar!

**Cliente:** E tem alguma promoção valendo agora em violão?

**Duda:** Tem sim! Atualmente temos dois violões com desconto ativo no sistema:

- *Crafter HT-100 Folk Aço Natural*: de R$ 2.399,00 com 18% de desconto por *R$ 1.967,18* (últimas 3 unidades)
- *Taylor 110e Dreadnought Natural*: de R$ 5.999,00 com 8% de desconto por *R$ 5.519,08*

Lembrando que esses preços de promoção não acumulam com o desconto de 5% do PIX, tá? Quer que eu te conte mais sobre algum deles?
