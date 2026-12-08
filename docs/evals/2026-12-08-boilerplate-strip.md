# Page-furniture stripping: retrieval before and after (2026-12-08)

What changed: running footers, headers, page numbers and "Table of Contents"
links are now removed before a filing is split into sections
([decision #40](../decisions.md)). Every filing was then rebuilt from bronze.

This is a qualitative record, not an evaluation. There is no labelled question
set yet (roadmap L12), so nothing here says whether retrieval got better or
worse overall.

## How to reproduce

```bash
docker compose exec -T worker python - --out /app/data/spot/before.md < scripts/spot_check_retrieval.py
docker compose exec worker python -m filingsage.cli rebuild --all
docker compose exec -T worker python - --out /app/data/spot/after.md < scripts/spot_check_retrieval.py
```

The "before" run is only possible against an index built by the old parser.

## The index

| | Before | After |
|---|---|---|
| Filings embedded | 239 | 239 |
| Chunks | 7,596 | 7,402 |
| Chunks matching `\| <year> Form 10-K/10-Q \|` | 235 | 0 |
| Chunks containing "Table of Contents" | 1,653 | 0 |
| Spot-check passages with either pattern (of 30) | 14 | 0 |

The last three rows test those two patterns only. They do not show that every
kind of page furniture is gone.

Qdrant held 7,402 points after the rebuild, the same as the chunk count.

## The rebuild

- 239 filings rebuilt, 1 skipped, 0 failed.
- Removed: 527 footers, 2,374 "Table of Contents" links, 1,406 running headers,
  2,762 page numbers, 0 inline fragments.
- Skipped: `0001104659-26-027729` (AMZN 8-K). It was already quarantined, and it
  yields no sections with or without stripping.
- Time: the command reported 46.5 minutes with the default batches (5 filings,
  20 s pause), on a MacBook Air. Wall-clock time was longer, about 88 minutes,
  because the machine went to sleep during the run.

## What visibly changed

- **Furniture:** the footers and "Table of Contents" lines that sat in the
  middle of passages are gone.
- **Passage boundaries moved.** Several previews now start at a different
  sentence, so passages are not one-to-one between the two runs.
- **Q1 (Apple competitive risks):** before, 3 risk-factor passages and 2 from the
  Business section's "Competition" text. After, all 5 are risk factors. The
  Business passages are still indexed; checked separately, the best two now rank
  6th and 9th.
- **Q2 (Apple outsourcing partners): mixed, arguably worse.** All 5 passages
  mention outsourcing partners, although the 200-character previews rarely reach
  the mention. But the two most direct passages in the FY2026 10-K moved down:
  the MD&A "Manufacturing Purchase Obligations" one from 1st to 13th, and the
  financial-statements note from 2nd to 10th. Both are still indexed. In the new
  MD&A chunk the outsourcing sentence starts at character 1,462 of 1,928, after
  other material. The likely cause is the moved boundary.
- **Q3, Q4 (JPMorgan):** same filings, sections, previews and order. Neither
  pattern appeared in these passages before.
- **Q5 (Tesla demand):** the first 4 results cover the same filings and sections
  as before. The 5th changed from a 10-K risk factor to a 10-Q MD&A passage.
- **Q6 (cross-company):** only Apple passages, both before and after. A question
  naming no company is not spread across companies. Stripping did not change
  that.

## Raw output: before

Generated 2026-12-08 09:08 UTC. Top 5 passages after rerank.

#### 1. What are Apple's main competitive risks?

Searched: AAPL

1. **AAPL 10-K** filed 2025-10-31, `risk_factors` (0000320193-25-000079)

   > markets, and some of the markets in which the Company competes have from time to time experienced little to no growth or contracted overall. If the Company is unable to compete successfully, its busin

   Page furniture in this passage: `| 2025 Form 10-K | 7`

2. **AAPL 10-K** filed 2026-11-03, `risk_factors` (0000320193-26-000026)

   > Company’s intellectual property, the Company’s ability to maintain a competitive advantage could be materially adversely affected. Apple Inc. | 2026 Form 10-K | 7 The Company’s products, services and 

   Page furniture in this passage: `| 2026 Form 10-K | 7`

3. **AAPL 10-K** filed 2025-10-31, `business` (0000320193-25-000079)

   > and price sensitivity on the part of consumers and businesses. The markets in which the Company competes are further defined by frequent introduction of new products and services, short product life c

   Page furniture in this passage: `| 2025 Form 10-K | 2`

4. **AAPL 10-K** filed 2026-11-03, `business` (0000320193-26-000026)

   > indirect distribution channels accounted for approximately 60% of total net sales. Competition The markets for the Company’s products and services are highly competitive and are characterized by aggre

   Page furniture in this passage: `| 2026 Form 10-K | 2`

5. **AAPL 10-K** filed 2025-10-31, `risk_factors` (0000320193-25-000079)

   > trademarks and copyrights and has registered, and applied to register, additional patents, trademarks and copyrights. In contrast, many of the Company’s competitors seek to compete primarily through a

   Page furniture in this passage: none


#### 2. How does Apple describe its reliance on outsourcing partners for manufacturing?

Searched: AAPL

1. **AAPL 10-K** filed 2026-11-03, `mdna` (0000320193-26-000026)

   > .8 billion, with $2.8 billion payable within 12 months. Manufacturing Purchase Obligations The Company utilizes several outsourcing partners to manufacture subassemblies for the Company’s products and

   Page furniture in this passage: `| 2026 Form 10-K | 28`

2. **AAPL 10-K** filed 2026-11-03, `financial_statements` (0000320193-26-000026)

   > a timely manner, or in identifying and obtaining sufficient quantities from an alternative source. In addition, component suppliers may fail, be subject to consolidation within a particular industry, 

   Page furniture in this passage: `| 2026 Form 10-K | 51`

3. **AAPL 10-Q** filed 2025-08-01, `mdna` (0000320193-25-000073)

   > period in 2024 due primarily to the impact of changes in unrecognized tax benefits, partially offset by a higher effective tax rate on foreign earnings. Apple Inc. | Q3 2025 Form 10-Q | 17 Liquidity a

   Page furniture in this passage: `| Q3 2025 Form 10-Q | 17`

4. **AAPL 10-K** filed 2025-10-31, `risk_factors` (0000320193-25-000079)

   > meet anticipated demand. Additionally, quality issues or other defects or deficiencies can adversely affect the success of new product and service introductions and market acceptance. New products, se

   Page furniture in this passage: none

5. **AAPL 10-K** filed 2025-10-31, `financial_statements` (0000320193-25-000079)

   > the supply of many components; however, the Company may not be able to extend or renew agreements for the supply of components on similar terms, or at all, and may not be successful in obtaining suffi

   Page furniture in this passage: `| 2025 Form 10-K | 46`


#### 3. Are there any ongoing legal proceedings at JPMorgan?

Searched: JPM

1. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > could result in judgments, settlements or penalties adverse to JPMorganChase, and any such resolution of legal proceedings could materially and adversely affect JPMorganChase’s business, financial con

   Page furniture in this passage: none

2. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > across national borders or sharing information among affiliates or with third parties such as vendors, thereby increasing compliance costs and operational risk • present situations where the applicabl

   Page furniture in this passage: none

3. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > those initiatives are implemented, such as requirements for: • establishing locally-based intermediate holding companies or operating subsidiaries • maintaining minimum amounts of capital or liquidity

   Page furniture in this passage: none

4. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > insolvent, JPMorganChase could: • incur losses • become involved in disputes and litigation with CCPs, the client’s bankruptcy estate and other creditors, or • be subject to investigations by governme

   Page furniture in this passage: none

5. **JPM 10-K** filed 2026-02-13, `business` (0001628280-26-008131)

   > part of its regulatory oversight, the CFPB has authority to take enforcement actions against firms that offer certain products and services to consumers using practices that are deemed to be unfair, d

   Page furniture in this passage: none


#### 4. What does JPMorgan say about credit risk in its loan portfolio?

Searched: JPM

1. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > financial institutions, asset managers, hedge funds, securities exchanges and government entities globally. Many of these transactions expose JPMorganChase to the credit risk of its clients and counte

   Page furniture in this passage: none

2. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > counterparty losses • disruption of trade routes and supply chains globally • events or conditions that cause previously uncorrelated market factors to become correlated (and vice versa) • the inabili

   Page furniture in this passage: none

3. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > effects on JPMorganChase’s businesses due to economic uncertainty resulting from political developments. • Market risks, including the effects that unfavorable economic and market events and condition

   Page furniture in this passage: none

4. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > limiting JPMorganChase's ability to recover amounts owed, or disputes with counterparties concerning the valuation of collateral could increase during significant market stress, volatility or illiquid

   Page furniture in this passage: none

5. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > or geography but also in related or dependent industries, wherever located. These conditions could also heighten concerns about the ability of customers of JPMorganChase’s consumer businesses who live

   Page furniture in this passage: none


#### 5. How did Tesla describe demand for its vehicles?

Searched: TSLA

1. **TSLA 10-K** filed 2026-01-29, `risk_factors` (0001628280-26-003952)

   > ability to meet demand for our services, such as Robotaxi, which are dependent upon the production and deployment of Tesla vehicles. We may be unable to grow our global product sales, delivery and ins

   Page furniture in this passage: `Table of Contents`

2. **TSLA 10-K** filed 2026-01-29, `risk_factors` (0001628280-26-003952)

   > and installation capabilities. If we experience production delays or inaccurately forecast demand, our business, financial condition and operating results may be harmed. Moreover, because of our uniqu

   Page furniture in this passage: none

3. **TSLA 10-Q** filed 2026-04-23, `mdna` (0001628280-26-026673)

   > announced changes in trade policy remain uncertain at this time, tariffs on imports and subsequent retaliatory tariffs could impact consumer spending and demand for durable goods and related services.

   Page furniture in this passage: `Table of Contents`

4. **TSLA 10-K** filed 2026-01-29, `risk_factors` (0001628280-26-003952)

   > and write-off costs, which may harm our business and operating results. We may be unable to meet our projected construction timelines, costs and production ramps at new factories, or we may experience

   Page furniture in this passage: none

5. **TSLA 10-K** filed 2026-01-29, `risk_factors` (0001628280-26-003952)

   > infrastructure tax credits, and certain regulatory credit programs tied to our products. These, and any similar actions in the future, may affect demand for our vehicles, and harm our growth, prospect

   Page furniture in this passage: none


#### 6. Which companies describe risks from regulation of artificial intelligence?

Searched: all companies

1. **AAPL 10-K** filed 2026-11-03, `risk_factors` (0000320193-26-000026)

   > has made significant investments in artificial intelligence technologies, infrastructure and personnel, including commitments to secure data center capacity, components, equipment and energy resources

   Page furniture in this passage: none

2. **AAPL 10-K** filed 2026-11-03, `risk_factors` (0000320193-26-000026)

   > keep pace with rapidly advancing technologies or prevent or timely detect such misuse. Apple Inc. | 2026 Form 10-K | 13 The divergent and rapidly evolving nature of legal and regulatory frameworks aro

   Page furniture in this passage: `| 2026 Form 10-K | 13`

3. **AAPL 10-Q** filed 2026-05-01, `risk_factors` (0000320193-26-000013)

   > incidents. In addition, attacks against the Company and its customers can escalate during periods of geopolitical tensions or conflict. Apple Inc. | Q2 2026 Form 10-Q | 21 The rapid advancement and wi

   Page furniture in this passage: `| Q2 2026 Form 10-Q | 21`

4. **AAPL 10-K** filed 2026-11-03, `risk_factors` (0000320193-26-000026)

   > other negative content and experiences. For example, many artificial intelligence technologies are inherently nondeterministic and may produce inconsistent, unpredictable or inaccurate outputs, making

   Page furniture in this passage: `| 2026 Form 10-K | 9`

5. **AAPL 10-Q** filed 2026-05-01, `risk_factors` (0000320193-26-000013)

   > . If the Company fails to adequately comply with these rules and requirements, the Company can be subject to litigation or government investigations, can be liable for associated investigatory expense

   Page furniture in this passage: `| Q2 2026 Form 10-Q | 23`


## Raw output: after

Generated 2026-12-08 10:49 UTC. Top 5 passages after rerank.

#### 1. What are Apple's main competitive risks?

Searched: AAPL

1. **AAPL 10-K** filed 2026-11-03, `risk_factors` (0000320193-26-000026)

   > The Company’s products, services and technologies face substantial competition from companies that have significant technical, marketing, distribution and other resources, as well as established hardw

   Page furniture in this passage: none

2. **AAPL 10-Q** filed 2026-07-31, `risk_factors` (0000320193-26-000020)

   > financial condition could be materially and adversely affected. Globally, several jurisdictions have adopted, or may in the future adopt, competition-related laws and regulations imposing wide-ranging

   Page furniture in this passage: none

3. **AAPL 10-K** filed 2025-10-31, `risk_factors` (0000320193-25-000079)

   > In contrast, many of the Company’s competitors seek to compete primarily through aggressive pricing and very low cost structures, and by imitating the Company’s products and infringing on its intellec

   Page furniture in this passage: none

4. **AAPL 10-K** filed 2026-11-03, `risk_factors` (0000320193-26-000026)

   > disallowed or restricted in its ability to charge such commissions in the U.S., or if similar restrictions are imposed or expanded in other jurisdictions, the Company’s business, revenue, gross margin

   Page furniture in this passage: none

5. **AAPL 10-K** filed 2026-11-03, `risk_factors` (0000320193-26-000026)

   > price can be materially adversely affected. Business Risks To remain competitive and stimulate customer demand, the Company must successfully manage frequent introductions and transitions of products,

   Page furniture in this passage: none


#### 2. How does Apple describe its reliance on outsourcing partners for manufacturing?

Searched: AAPL

1. **AAPL 10-K** filed 2025-10-31, `risk_factors` (0000320193-25-000079)

   > technologies may replace or supersede existing offerings and may produce lower revenues and lower profit margins. The Company may not be able to successfully manage future introductions and transition

   Page furniture in this passage: none

2. **AAPL 10-K** filed 2026-11-03, `risk_factors` (0000320193-26-000026)

   > produce lower revenue and lower profit margins. Furthermore, the introduction of emerging technologies, such as artificial intelligence agents that require access to personal data, creates privacy and

   Page furniture in this passage: none

3. **AAPL 10-K** filed 2026-11-03, `risk_factors` (0000320193-26-000026)

   > . representing a majority of the Company’s total net sales, and the Company believes that it generally benefits from growth in international trade. A significant majority of the Company’s manufacturin

   Page furniture in this passage: none

4. **AAPL 10-Q** filed 2026-07-31, `mdna` (0000320193-26-000020)

   > utilizes several outsourcing partners to manufacture subassemblies for the Company’s products and to perform final assembly and testing of finished products. The Company also obtains individual compon

   Page furniture in this passage: none

5. **AAPL 10-Q** filed 2025-05-02, `risk_factors` (0000320193-25-000057)

   > global business with sales outside the U.S. representing a majority of the Company’s total net sales, and the Company believes that it generally benefits from growth in international trade. A signific

   Page furniture in this passage: none


#### 3. Are there any ongoing legal proceedings at JPMorgan?

Searched: JPM

1. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > could result in judgments, settlements or penalties adverse to JPMorganChase, and any such resolution of legal proceedings could materially and adversely affect JPMorganChase’s business, financial con

   Page furniture in this passage: none

2. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > across national borders or sharing information among affiliates or with third parties such as vendors, thereby increasing compliance costs and operational risk • present situations where the applicabl

   Page furniture in this passage: none

3. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > those initiatives are implemented, such as requirements for: • establishing locally-based intermediate holding companies or operating subsidiaries • maintaining minimum amounts of capital or liquidity

   Page furniture in this passage: none

4. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > insolvent, JPMorganChase could: • incur losses • become involved in disputes and litigation with CCPs, the client’s bankruptcy estate and other creditors, or • be subject to investigations by governme

   Page furniture in this passage: none

5. **JPM 10-K** filed 2026-02-13, `business` (0001628280-26-008131)

   > part of its regulatory oversight, the CFPB has authority to take enforcement actions against firms that offer certain products and services to consumers using practices that are deemed to be unfair, d

   Page furniture in this passage: none


#### 4. What does JPMorgan say about credit risk in its loan portfolio?

Searched: JPM

1. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > financial institutions, asset managers, hedge funds, securities exchanges and government entities globally. Many of these transactions expose JPMorganChase to the credit risk of its clients and counte

   Page furniture in this passage: none

2. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > counterparty losses • disruption of trade routes and supply chains globally • events or conditions that cause previously uncorrelated market factors to become correlated (and vice versa) • the inabili

   Page furniture in this passage: none

3. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > effects on JPMorganChase’s businesses due to economic uncertainty resulting from political developments. • Market risks, including the effects that unfavorable economic and market events and condition

   Page furniture in this passage: none

4. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > limiting JPMorganChase's ability to recover amounts owed, or disputes with counterparties concerning the valuation of collateral could increase during significant market stress, volatility or illiquid

   Page furniture in this passage: none

5. **JPM 10-K** filed 2026-02-13, `risk_factors` (0001628280-26-008131)

   > or geography but also in related or dependent industries, wherever located. These conditions could also heighten concerns about the ability of customers of JPMorganChase’s consumer businesses who live

   Page furniture in this passage: none


#### 5. How did Tesla describe demand for its vehicles?

Searched: TSLA

1. **TSLA 10-K** filed 2026-01-29, `risk_factors` (0001628280-26-003952)

   > services, such as Robotaxi, which are dependent upon the production and deployment of Tesla vehicles. We may be unable to grow our global product sales, delivery and installation capabilities and our 

   Page furniture in this passage: none

2. **TSLA 10-K** filed 2026-01-29, `risk_factors` (0001628280-26-003952)

   > inaccurately forecast demand, our business, financial condition and operating results may be harmed. Moreover, because of our unique expertise with our vehicles, we recommend that our vehicles be serv

   Page furniture in this passage: none

3. **TSLA 10-Q** filed 2026-04-23, `mdna` (0001628280-26-026673)

   > policy remain uncertain at this time, tariffs on imports and subsequent retaliatory tariffs could impact consumer spending and demand for durable goods and related services. Furthermore, certain provi

   Page furniture in this passage: none

4. **TSLA 10-K** filed 2026-01-29, `risk_factors` (0001628280-26-003952)

   > which may harm our business and operating results. We may be unable to meet our projected construction timelines, costs and production ramps at new factories, or we may experience difficulties in gene

   Page furniture in this passage: none

5. **TSLA 10-Q** filed 2026-07-23, `mdna` (0001628280-26-049270)

   > an impact on the pricing of, and order rate for our vehicles, and in turn our operating margin. Changes in government and economic policies, incentives or tariffs may also impact our production, cost 

   Page furniture in this passage: none


#### 6. Which companies describe risks from regulation of artificial intelligence?

Searched: all companies

1. **AAPL 10-K** filed 2026-11-03, `risk_factors` (0000320193-26-000026)

   > result in reputational, competitive and financial harm to the Company, regulatory action, legal liability, and other adverse effects to the Company’s business. Artificial intelligence technologies are

   Page furniture in this passage: none

2. **AAPL 10-K** filed 2026-11-03, `risk_factors` (0000320193-26-000026)

   > The Company may also have to incur significant expenditures to adapt to new legal frameworks and adjust its offerings in certain jurisdictions if the legal frameworks on artificial intelligence are no

   Page furniture in this passage: none

3. **AAPL 10-K** filed 2026-11-03, `risk_factors` (0000320193-26-000026)

   > and harms. The use of artificial intelligence in the development and operation of operating system software, applications and services may also give rise to additional risks from errors, bugs or vulne

   Page furniture in this passage: none

4. **AAPL 10-Q** filed 2026-05-01, `risk_factors` (0000320193-26-000013)

   > incidents. In addition, attacks against the Company and its customers can escalate during periods of geopolitical tensions or conflict. The rapid advancement and widespread dissemination of artificial

   Page furniture in this passage: none

5. **AAPL 10-Q** filed 2026-05-01, `risk_factors` (0000320193-26-000013)

   > for associated investigatory expenses, and can incur significant fees or fines. The Company is also subject to new and changing laws, regulations and other legal obligations regarding online safety, i

   Page furniture in this passage: none

