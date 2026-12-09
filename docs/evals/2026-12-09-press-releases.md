# Earnings press releases and 8-K cover text: before and after

Measured 8 and 9 December 2026 on the local stack (10 tickers, 239 embedded filings). Records what indexing 8-K Exhibit 99.1 ([decision #44](../decisions.md)) and dropping 8-K cover text from search results ([#45](../decisions.md)) changed for five "latest quarter revenue" questions, and what the reranker does to the passages that hold the figure. Nothing was tuned: the reranker, the fusion and the prompt are as they were. Input for the golden dataset and the retrieval work in roadmap L12.

## How to reproduce

```bash
docker compose exec -T api python - < scripts/measure_latest_quarter.py            # ranks, then each question asked 3 times
docker compose exec -T api python - --asks 0 < scripts/measure_latest_quarter.py   # ranks only: no model tokens
python scripts/check_example_questions.py --repeat 3                                # the dashboard's examples
```

"Before" is the same script run on the index as it stood before this change (commit `6abb81c`, 16:43 UTC on 8 December). "Holds the figure" means the passage text contains the quarter's revenue as a fixed pattern in the script: a checkable test, not a relevance judgement. The figures are each company's newest earnings release (Tesla $28,046M, Alphabet $127,577M, JPMorgan $50,172M, NVIDIA $115,844M, Meta $64,601M); the first four match XBRL, and NVIDIA's release was ahead of its 10-Q, so its figure is the release's own.

## What was done to the index

| Step | Measured |
|---|---|
| `backfill-exhibits` | 62 earnings 8-Ks (item 2.02) checked; 62 had an Exhibit 99.1 and were fetched, 0 without one, 0 failed, 79 s. A second run: 0 fetched, 62 already there, 0 failed, and no requests to SEC for them. |
| Parse check before rebuilding | All 62 decode as UTF-8; none lacks text; 1,453 chunks, none over 384 tokens. 52 releases contain HTML tables, whose rows were kept whole; 10 have none (6 of Tesla's 11 and 4 of UnitedHealth's 5): they are slide images with the text hidden behind them, so there are no rows to keep. |
| `rebuild --all --with-exhibit` | 62 rebuilt, 0 skipped, 0 failed, 5.7 min. Chunks for those filings 142 → 1,595. |
| Whole index | 9,439 → 10,892 chunks (Qdrant's point count matches). 1,453 are `press_release`. |
| Cover-text rule | Against every 8-K chunk under Item 2.02 or 9.01 before the change: 214 of 218 dropped, all pointers, exhibit lists or signature blocks; 4 kept (JPMorgan's three headline-results passages and a 242-character forward-looking-statements tail). In the live searches below it removed 0–4 of the 40 candidates. |

## Where the passages with the figure rank

Fused rank is the position after hybrid search; rerank rank is after the cross-encoder, over the same candidates. The model is shown the top 8 after reranking.

| Question | Before: passages holding the figure (fused → rerank) | Reaches the model? | After (fused → rerank) | Reaches the model? |
|---|---|---|---|---|
| Tesla | 10-Q MD&A 6 → 18; two statements 37 → 40, 40 → 25 | no | 8-K release 9 → 28; 10-Q MD&A 15 → 24 | **no** |
| Alphabet | 10-Q MD&A 2 → 13, 15 → 27; statements 30 → 33, 37 → 40 | no | 10-Q MD&A 3 → 17, 19 → 29; release 7 → **2**, 8 → **4**, 16 → 9, 25 → 38; statements 39 → 33 | **yes** (release, ranks 2 and 4) |
| JPMorgan | 10-Q 29 → 18, 37 → 9 | no | release 1 → 14, 15 → **6**; 10-Q 35 → 18 | **yes** (release, rank 6) |
| NVIDIA | none among the 40 candidates | no | release 4 → **2**, 14 → 24 | **yes** (release, rank 2) |
| Meta | 10-Q statements 5 → 31; MD&A 24 → 13, 28 → 24 | no | release 2 → **2**, 14 → 37; 10-Q statements 7 → 29; MD&A 27 → 13, 34 → 24 | **yes** (release, rank 2) |

**The reranker still demotes the best-ranked passage.** In every question the passage that search placed highest among those holding the figure was moved down: Tesla 9 → 28, Alphabet 3 → 17, JPMorgan 1 → 14, Meta 7 → 29, NVIDIA 14 → 24 (NVIDIA's other release passage went 4 → 2). The cross-encoder (`ms-marco-MiniLM-L-6-v2`) also moves some such passages up, so what changed for four questions is that the release now holds a passage it likes, not that it stopped demoting. Not tuned; for L12.

## Answers

Each question asked three times through `POST /qa`; the cited sections come from `/citations`. Providers: Groq's free daily token limit (200,000) ran out during the first session, so the "before" run and the first "after" run are not like-for-like. The API log counts for the first "after" run: 13 of its 15 questions fell back from Groq to Gemini (12 Groq rate limits, 1 connection error) and 2 of those got no reply from Gemini (a 503 and a name-resolution error), so 11 were answered by Gemini and 2 by Groq. After Groq's quota returned (9 December, 09:13 UTC) all 15 were asked again with no provider error in the log. "No model reply" is the canned insufficient-evidence text returned although search found candidates; it is never counted as insufficient evidence.

| Question | Before (mostly Groq) | After, run 1 (mostly Gemini) | After, run 2 (Groq) |
|---|---|---|---|
| Tesla | answered 0, partial 0, insufficient 3; figure stated 0 | answered 0, partial 2, insufficient 1; figure 0 | answered 0, partial 0, insufficient 3; figure 0 |
| Alphabet | answered 2, partial 1; figure 0 (gave the previous quarter, or segments only) | answered 2, no reply 1; figure 2 | answered 3; figure 3 |
| JPMorgan | answered 3; figure 0 (all three said about $50.8B, which is neither the reported $50.2B nor the managed $50.9B) | answered 3; figure 3 | answered 3; figure 3 |
| NVIDIA | answered 3; figure 0 (all three gave the **previous** quarter, $96.2B) | answered 3; figure 3 | answered 3; figure 3 |
| Meta | answered 2, insufficient 1; figure 1 (mixed providers) | answered 2, no reply 1; figure 2 | answered 3; figure 3 |

"Figure stated" is a pattern match on the answer, so "answered" overstates quality before the change: of the 10 answers the before column counts as answered, 1 stated the right figure. After, the answers cite `press_release` for Alphabet, NVIDIA and Meta; for JPMorgan they cite the 8-K releases of 14 July and 13 October and report the change as quarter on quarter ($57.3B → $50.2B, about −12%), not the year-on-year +8% in XBRL; Tesla's get no citation.

The dashboard examples (`check_example_questions.py --repeat 3`, after): all four answered 3 of 3.

## Where Tesla fails

Not in sectioning and no longer in what is indexed. The passage that answers it is in the index and in the candidates: **"Total quarterly revenue was roughly flat YoY at $28.0B"** (chunk 20909, from the 21 October update) is 9th of 36 after search. The cross-encoder scores it −5.63, 28th of 36, below the webcast boilerplate ("A D D I T I O N A L I N F O R M A T I O N WEBCAST INFORMATION…", −1.10), the delivery reports of 2 July and 2 October (−1.15, −1.26) and the previous quarter's highlights slide (−1.45), which take places 3 to 8. So the failure is at **rerank**; retrieval got it into the candidates, and the model, shown eight passages without it, correctly says it can't find a figure. Ranking by search alone would not have saved it: 9th is outside the eight.

Possible reasons, neither tested here: its slide text is one long blob per slide, so the passage opens with a section of unrelated bullets; and the boilerplate and delivery passages repeat the words "quarter", "results" and "Tesla" many times. Webcast and "additional information" passages from releases are the same kind of text as the cover wording that decision #45 drops from Items 2.02 and 9.01, but they sit inside the press release, where the rule does not look.

## Limits of these numbers

- 3 asks per question per run, each provider's default sampling settings; a question that answers 3 of 3 can still fail.
- The first "after" run mixes providers (above). The before run mixes them too (Groq for the first four questions, a mix for Meta). The ranks are provider-independent and are the firmer result.
- Five questions on five companies, all latest-quarter revenue. The figure pattern would also match a passage that quotes the number for another reason.
- The 1,453 release chunks make up 13% of the index, so questions that name no company now draw on them too. Not measured.
- Gemini's call has no timeout of its own: one call ran past 180 seconds and ended in "Server disconnected", which is how `/qa` can hang when Groq is out. Not changed here.

## Raw output: before

### Ranks and answers (16:43 UTC, 8 December), Tesla, Alphabet, JPMorgan, NVIDIA; Meta ranks

Generated 2026-12-08 16:43 UTC.

#### How did Tesla's revenue change in its latest quarter?

Revenue to find: $28,046M.
Searched TSLA since 2026-06-11: 40 candidates; the model sees the top 8 after rerank.

| Passage holding the figure | Fused rank | Rerank rank | Model sees it |
|---|---|---|---|
| 10-Q 2026-10-22 `mdna` (chunk 14014) | 6 | 18 | no |
| 10-Q 2026-10-22 `financial_statements` (chunk 13957) | 37 | 40 | no |
| 10-Q 2026-10-22 `financial_statements` (chunk 13948) | 40 | 25 | no |

Top 8 after rerank: 8-K 2026-07-22 `results_of_operations`; 8-K 2026-10-21 `results_of_operations`; 10-Q 2026-10-22 `mdna`; 10-Q 2026-10-22 `financial_statements`; 10-Q 2026-07-23 `financial_statements`; 8-K 2026-07-22 `financial_statements_exhibits`; 8-K 2026-10-21 `financial_statements_exhibits`; 10-Q 2026-10-22 `financial_statements`

Asked 3 times: answered 0, partial 0, insufficient 3; states $28,046M in 0.

1. *insufficient*: The provided excerpts do not contain any specific revenue figures or information about how Tesla's revenue changed in its latest quarter, so the question cannot be answered with the available evidence.

2. *insufficient*: The provided excerpts do not contain any information about Tesla's revenue amount or how it changed in the latest quarter, so the question cannot be answered from the given data.

3. *insufficient*: The provided excerpts do not contain any specific figures or statements about Tesla's total revenue or its change in the latest quarter, so the question cannot be answered with the available information.

#### How did Google's revenue change in its latest quarter?

Revenue to find: $127,577M.
Searched GOOGL since 2026-06-11: 40 candidates; the model sees the top 8 after rerank.

| Passage holding the figure | Fused rank | Rerank rank | Model sees it |
|---|---|---|---|
| 10-Q 2026-10-29 `mdna` (chunk 9764) | 2 | 13 | no |
| 10-Q 2026-10-29 `mdna` (chunk 9762) | 15 | 27 | no |
| 10-Q 2026-10-29 `financial_statements` (chunk 9690) | 30 | 33 | no |
| 10-Q 2026-10-29 `financial_statements` (chunk 9691) | 37 | 40 | no |

Top 8 after rerank: 10-Q 2026-07-23 `mdna`; 10-Q 2026-07-23 `financial_statements`; 10-Q 2026-07-23 `mdna`; 10-Q 2026-10-29 `mdna`; 10-Q 2026-07-23 `mdna`; 10-Q 2026-07-23 `mdna`; 10-Q 2026-10-29 `mdna`; 10-Q 2026-10-29 `mdna`

Asked 3 times: answered 2, partial 1, insufficient 0; states $127,577M in 0.

1. *answered*: In its most recent quarter (the three months ended September 30, 2026), Google’s overall revenue grew. The company reported higher earnings across its key businesses: Google Cloud revenue rose by $15.6 billion, Google subscriptions, platforms and devices revenue grew by $1.4 billion, YouTube‑ads revenue increased by $946 million, and Google Network revenue was up $101 million compared with the prior year quarter. These segment gains indicate that total revenue rose year‑over‑year in the latest quarter.
   Cited: 10-Q 2026-10-29 `mdna`

2. *answered*: In the quarter ended June 30 2026, Google reported total revenues of $119.8 billion, which is an increase of $23.4 billion – roughly a 24% rise – compared with $96.4 billion in the comparable quarter a year earlier.
   Cited: 10-Q 2026-07-23 `financial_statements`; 10-Q 2026-07-23 `mdna`

3. *partial*: The excerpts do not contain a clear figure for Google’s total revenue change in its most recent quarter (the three months ended September 30, 2026). The July 23 2026 filing provides total revenue for the quarter ended June 30 2026 (showing an increase to $119.8 billion) (see chunk 9630), but the later October 29 2026 filing only gives segment‑level revenue changes for the quarter ended September 30 2026 without reporting the aggregate total revenue figure (see chunk 9766). Therefore, we cannot determine the overall revenue change for the latest quarter from the provided excerpts.
   Cited: 10-Q 2026-07-23 `mdna`; 10-Q 2026-10-29 `mdna`

#### How did JPMorgan's revenue change in its latest quarter?

Revenue to find: $50,172M.
Searched JPM since 2026-06-11: 40 candidates; the model sees the top 8 after rerank.

| Passage holding the figure | Fused rank | Rerank rank | Model sees it |
|---|---|---|---|
| 10-Q 2026-11-03 `other` (chunk 17527) | 29 | 18 | no |
| 10-Q 2026-11-03 `other` (chunk 17538) | 37 | 9 | no |

Top 8 after rerank: 8-K 2026-07-14 `results_of_operations`; 8-K 2026-10-13 `results_of_operations`; 10-Q 2026-08-06 `other`; 10-Q 2026-08-06 `other`; 10-Q 2026-08-06 `other`; 10-Q 2026-11-03 `other`; 8-K 2026-07-14 `regulation_fd`; 10-Q 2026-11-03 `other`

Asked 3 times: answered 3, partial 0, insufficient 0; states $50,172M in 0.

1. *answered*: In the third quarter of 2026 (the latest quarter reported), JPMorgan’s total net revenue rose to about $50.8 billion, an increase of roughly $5.4 billion versus $45.4 billion in the same quarter of 2025 (about a 12% year‑over‑year rise).
   Cited: 10-Q 2026-11-03 `other`

2. *answered*: In JPMorgan's most recent quarter (the three months ended September 30, 2026), total net revenue grew versus the same quarter a year earlier. Consumer & Community Banking revenue rose from $19,473 million in 2025 to $21,171 million in 2026 (about a 9% increase). Commercial & Investment Bank revenue climbed from $19,878 million to $22,734 million (roughly 14% higher). Asset & Wealth Management revenue increased from $6,066 million to $6,909 million (about a 14% rise). Overall, the firm’s combined net revenue grew from roughly $45.4 billion to $50.8 billion, an increase of about $5.4 billion (≈12%).
   Cited: 10-Q 2026-11-03 `other`

3. *answered*: In the most recent quarter (the three months ended September 30, 2026), JPMorgan’s total net revenue rose to about $50.8 billion, up roughly $5.4 billion (≈12 %) from $45.4 billion in the comparable quarter of 2025. All three major segments saw higher revenue: Consumer & Community Banking revenue grew to $21.2 billion from $19.5 billion, Commercial & Investment Bank revenue rose to $22.7 billion from $19.9 billion, and Asset & Wealth Management revenue increased to $6.9 billion from $6.1 billion.
   Cited: 10-Q 2026-11-03 `other`

#### How did NVIDIA's revenue change in its latest quarter?

Revenue to find: $115,844M.
Searched NVDA since 2026-06-11: 40 candidates; the model sees the top 8 after rerank.

**No candidate holds the figure.**

Top 8 after rerank: 10-Q 2026-08-26 `financial_statements`; 10-Q 2026-08-26 `financial_statements`; 8-K 2026-08-26 `results_of_operations`; 8-K 2026-11-17 `results_of_operations`; 10-Q 2026-08-26 `financial_statements`; 10-Q 2026-08-26 `financial_statements`; 10-Q 2026-08-26 `financial_statements`; 10-Q 2026-08-26 `risk_factors`

Asked 3 times: answered 3, partial 0, insufficient 0; states $115,844M in 0.

1. *answered*: In the most recent quarter (three months ended July 26, 2026), NVIDIA reported total revenue of $96.2 billion, up from $46.7 billion in the comparable quarter a year earlier – an increase of roughly $49.5 billion, or about a 106% rise.
   Cited: 10-Q 2026-08-26 `financial_statements`

2. *answered*: In the most recent quarter reported (the quarter ended July 26, 2026, NVIDIA’s second quarter of fiscal year 2026), total revenue was $96,221 million, up from $46,743 million in the comparable quarter a year earlier. This represents an increase of $49,478 million, or roughly a 106% rise year‑over‑year.
   Cited: 10-Q 2026-08-26 `financial_statements`

3. *answered*: Revenue for the quarter ended July 26 2026 was $96,221 million, up from $46,743 million in the comparable quarter a year earlier – an increase of $49,478 million, or roughly 106%.
   Cited: 10-Q 2026-08-26 `financial_statements`

#### How did Meta's revenue change in its latest quarter?

Revenue to find: $64,601M.
Searched META since 2026-06-11: 40 candidates; the model sees the top 8 after rerank.

| Passage holding the figure | Fused rank | Rerank rank | Model sees it |
|---|---|---|---|
| 10-Q 2026-10-22 `financial_statements` (chunk 11437) | 5 | 31 | no |
| 10-Q 2026-10-22 `mdna` (chunk 11499) | 24 | 13 | no |
| 10-Q 2026-10-22 `mdna` (chunk 11500) | 28 | 24 | no |

Top 8 after rerank: 10-Q 2026-10-22 `mdna`; 10-Q 2026-07-30 `mdna`; 8-K 2026-07-29 `results_of_operations`; 10-Q 2026-07-30 `mdna`; 10-Q 2026-10-22 `mdna`; 10-Q 2026-07-30 `mdna`; 10-Q 2026-07-30 `risk_factors`; 8-K 2026-10-21 `material_agreement`

### Meta, asked on its own (17:01 UTC)

Asked 3 times: answered 2, partial 0, insufficient 1, no model reply 0; states $64,601M in 1.

1. *insufficient*: The provided excerpts do not contain enough information to determine how Meta's total revenue changed in its latest quarter.

2. *answered*: In Meta's latest reported quarter (three months ended September 30, 2026), foreign exchange rates had an unfavorable impact on revenue. On a constant currency basis, total revenue would have been $64.71 billion ($113 million higher than actual total revenue) and advertising revenue would have been $63.16 billion ($96 million higher than actual advertising revenue). During Q3 2026, the average price per ad increased by 14% year-over-year. Family of Apps (FoA) other revenue grew 59% to $407 million higher year-over-year, driven by WhatsApp paid messaging and subscriptions. Meanwhile, Reality Labs (RL) revenue fell 6% (down $27 million) due to lower Meta Quest sales despite higher sales of AI glasses. For comparison, in the preceding quarter (Q2 2026 ended June 30, 2026), total revenue grew 28% year-over-year (27% constant currency) to $60.80 billion.
   Cited: 10-Q 2026-07-30 `mdna`; 10-Q 2026-10-22 `mdna`

3. *answered*: In Meta's latest reported quarter (the three months ended September 30, 2026), actual total revenue was approximately $64.60 billion (calculated as constant currency total revenue of $64.71 billion minus an unfavorable foreign exchange impact of $113 million). Advertising revenue on a constant currency basis was $63.16 billion, which was $96 million higher than actual advertising revenue. Average price per ad grew 14% year-over-year, driven primarily by online commerce advertising demand. Family of Apps (FoA) other revenue grew $407 million, or 59%, year-over-year due to WhatsApp paid messaging and subscriptions. Meanwhile, Reality Labs (RL) revenue decreased $27 million, or 6%, year-over-year due to lower Meta Quest sales, partially offset by higher AI glasses sales.
   Cited: 10-Q 2026-10-22 `mdna`

## Raw output: after

### Ranks (18:03 UTC, 8 December)


#### How did Tesla's revenue change in its latest quarter?

Revenue to find: $28,046M.
Searched TSLA since 2026-06-11: 36 candidates; the model sees the top 8 after rerank.

| Passage holding the figure | Fused rank | Rerank rank | Model sees it |
|---|---|---|---|
| 8-K 2026-10-21 `press_release` (chunk 20909) | 9 | 28 | no |
| 10-Q 2026-10-22 `mdna` (chunk 14014) | 15 | 24 | no |

Top 8 after rerank: 8-K 2026-10-21 `press_release`; 10-Q 2026-10-22 `mdna`; 8-K 2026-07-22 `press_release`; 8-K 2026-07-02 `press_release`; 8-K 2026-10-02 `press_release`; 8-K 2026-07-22 `press_release`; 8-K 2026-10-02 `press_release`; 8-K 2026-07-02 `press_release`

#### How did Google's revenue change in its latest quarter?

Revenue to find: $127,577M.
Searched GOOGL since 2026-06-11: 40 candidates; the model sees the top 8 after rerank.

| Passage holding the figure | Fused rank | Rerank rank | Model sees it |
|---|---|---|---|
| 10-Q 2026-10-29 `mdna` (chunk 9764) | 3 | 17 | no |
| 8-K 2026-10-28 `press_release` (chunk 20133) | 7 | 2 | yes |
| 8-K 2026-10-28 `press_release` (chunk 20134) | 8 | 4 | yes |
| 8-K 2026-10-28 `press_release` (chunk 20135) | 16 | 9 | no |
| 10-Q 2026-10-29 `mdna` (chunk 9762) | 19 | 29 | no |
| 8-K 2026-10-28 `press_release` (chunk 20145) | 25 | 38 | no |
| 10-Q 2026-10-29 `financial_statements` (chunk 9690) | 39 | 33 | no |

Top 8 after rerank: 8-K 2026-07-22 `press_release`; 8-K 2026-10-28 `press_release`; 10-Q 2026-07-23 `mdna`; 8-K 2026-10-28 `press_release`; 10-Q 2026-07-23 `financial_statements`; 10-Q 2026-07-23 `mdna`; 10-Q 2026-10-29 `mdna`; 10-Q 2026-07-23 `mdna`

#### How did JPMorgan's revenue change in its latest quarter?

Revenue to find: $50,172M.
Searched JPM since 2026-06-11: 38 candidates; the model sees the top 8 after rerank.

| Passage holding the figure | Fused rank | Rerank rank | Model sees it |
|---|---|---|---|
| 8-K 2026-10-13 `press_release` (chunk 20205) | 1 | 14 | no |
| 8-K 2026-10-13 `press_release` (chunk 20200) | 15 | 6 | yes |
| 10-Q 2026-11-03 `other` (chunk 17527) | 35 | 18 | no |

Top 8 after rerank: 8-K 2026-07-14 `results_of_operations`; 8-K 2026-10-13 `results_of_operations`; 10-Q 2026-08-06 `other`; 10-Q 2026-08-06 `other`; 8-K 2026-07-14 `press_release`; 8-K 2026-10-13 `press_release`; 10-Q 2026-11-03 `other`; 8-K 2026-07-14 `regulation_fd`

#### How did NVIDIA's revenue change in its latest quarter?

Revenue to find: $115,844M.
Searched NVDA since 2026-06-11: 37 candidates; the model sees the top 8 after rerank.

| Passage holding the figure | Fused rank | Rerank rank | Model sees it |
|---|---|---|---|
| 8-K 2026-11-17 `press_release` (chunk 20609) | 4 | 2 | yes |
| 8-K 2026-11-17 `press_release` (chunk 20622) | 14 | 24 | no |

Top 8 after rerank: 8-K 2026-08-26 `press_release`; 8-K 2026-11-17 `press_release`; 8-K 2026-08-26 `press_release`; 8-K 2026-08-26 `press_release`; 8-K 2026-11-17 `press_release`; 10-Q 2026-08-26 `financial_statements`; 8-K 2026-11-17 `press_release`; 10-Q 2026-08-26 `financial_statements`

#### How did Meta's revenue change in its latest quarter?

Revenue to find: $64,601M.
Searched META since 2026-06-11: 38 candidates; the model sees the top 8 after rerank.

| Passage holding the figure | Fused rank | Rerank rank | Model sees it |
|---|---|---|---|
| 8-K 2026-10-21 `press_release` (chunk 20339) | 2 | 2 | yes |
| 10-Q 2026-10-22 `financial_statements` (chunk 11437) | 7 | 29 | no |
| 8-K 2026-10-21 `press_release` (chunk 20350) | 14 | 37 | no |
| 10-Q 2026-10-22 `mdna` (chunk 11499) | 27 | 13 | no |
| 10-Q 2026-10-22 `mdna` (chunk 11500) | 34 | 24 | no |

Top 8 after rerank: 8-K 2026-07-29 `press_release`; 8-K 2026-10-21 `press_release`; 10-Q 2026-10-22 `mdna`; 10-Q 2026-07-30 `mdna`; 10-Q 2026-07-30 `mdna`; 10-Q 2026-10-22 `mdna`; 8-K 2026-10-21 `press_release`; 8-K 2026-10-21 `press_release`

### Answers, run 1 (18:04 UTC, 8 December; mostly Gemini)

#### How did Tesla's revenue change in its latest quarter?
Revenue to find: $28,046M.
|---|---|---|---|
Asked 3 times: answered 0, partial 2, insufficient 1, no model reply 0; states $28,046M in 0.
1. *partial*: The provided excerpts do not contain any specific information about how Tesla's revenue changed (e.g., increase or decrease) in its most recent quarter.
   Cited: 8-K 2026-07-22 `press_release`; 8-K 2026-10-21 `press_release`
2. *insufficient*: The provided excerpts do not contain any specific revenue figures or a description of how revenue changed in Tesla's most recent quarter, so the change cannot be determined from this information.
3. *partial*: The provided filing excerpts do not contain specific quarterly revenue figures or the exact percentage/dollar change in Tesla's revenue for its latest quarter (Q3 2026). However, the excerpts note that in Q3 2026, Tesla achieved its second consecutive quarter of trailing twelve-month (TTM) revenue exceeding $100 billion, following Q2 2026 when it first crossed the $100 billion TTM revenue mark.
   Cited: 8-K 2026-07-22 `press_release`; 8-K 2026-10-21 `press_release`
#### How did Google's revenue change in its latest quarter?
Revenue to find: $127,577M.
|---|---|---|---|
Asked 3 times: answered 2, partial 0, insufficient 0, no model reply 1; states $127,577M in 2.
1. *no model reply*: I don't have enough information in the filings I've indexed to answer this.
2. *answered*: In the third quarter of 2026 (ended September 30, 2026), Alphabet's consolidated revenues increased 25% year-over-year (25% in constant currency) to $127.6 billion. Within segments, Google Services revenues grew 11% to $96.3 billion, supported by 12% growth in Google Search & other and a $1.4 billion increase in Google subscriptions, platforms, and devices revenues. Google Cloud revenues increased 103% year-over-year to $30.7 billion (up $15.6 billion), driven by growth in GCP across enterprise AI infrastructure, enterprise AI solutions, core GCP services, and TPU system sales.
   Cited: 10-Q 2026-10-29 `mdna`; 8-K 2026-10-28 `press_release`
3. *answered*: In Alphabet's latest reported quarter (Q3 2026, ended September 30, 2026), consolidated revenues increased 25% year-over-year (and 25% in constant currency) to $127.6 billion ($127,577 million), compared to $102,346 million in Q3 2025. Segment results for the quarter include: Google Services revenues increased 11% year-over-year to $96.3 billion, led by 12% growth in Google Search & other; Google Cloud revenues delivered record growth, increasing 103% year-over-year (an increase of $15.6 billion) to $30.7 billion.
   Cited: 10-Q 2026-10-29 `mdna`; 8-K 2026-10-28 `press_release`
#### How did JPMorgan's revenue change in its latest quarter?
Revenue to find: $50,172M.
|---|---|---|---|
Asked 3 times: answered 3, partial 0, insufficient 0, no model reply 0; states $50,172M in 3.
1. *answered*: In the third quarter of 2026 (JPMorgan's latest reported quarter in the provided filings), the Firm generated reported revenue of $50.2 billion and managed revenue of $50.9 billion. This represents a sequential decrease compared to the second quarter of 2026, when reported revenue was $57.3 billion and managed revenue was $58.0 billion. The excerpts for Q3 2026 do not include the year-over-year percentage change or previous year comparison for total revenue. However, for Q2 2026, total net revenue on a managed basis increased by 27% year-over-year to $58,022 million from $45,680 million in Q2 2025.
   Cited: 10-Q 2026-08-06 `other`; 8-K 2026-07-14 `press_release`; 8-K 2026-10-13 `press_release`
2. *answered*: In JPMorgan's latest reported quarter (Q3 2026, ended September 30, 2026), the Firm reported revenue of $50.2 billion and managed revenue of $50.9 billion. This represents a sequential decrease from Q2 2026, when reported revenue was $57.3 billion and managed revenue was $58.0 billion. In Q2 2026, total net revenue had grown 27% year-over-year to $58,022 million from $45,680 million in Q2 2025. The provided filings do not include year-over-year revenue comparisons for Q3 2026, though Q3 net income grew to $15.3 billion from $14.4 billion in Q3 2025.
   Cited: 10-Q 2026-08-06 `other`; 8-K 2026-07-14 `press_release`; 8-K 2026-10-13 `press_release`; 8-K 2026-10-13 `results_of_operations`
3. *answered*: In JPMorgan Chase's latest reported quarter in the provided filings (Q3 2026), reported revenue was $50.2 billion and managed revenue was $50.9 billion. The Q3 2026 press release does not provide a year-over-year comparison for total net revenue; however, compared sequentially to Q2 2026 (when reported revenue was $57.3 billion and managed revenue was $58.0 billion), revenue decreased in Q3 2026. For Q2 2026, total net revenue on a managed basis increased by 27% year-over-year to $58,022 million compared to $45,680 million in Q2 2025.
   Cited: 10-Q 2026-08-06 `other`; 8-K 2026-07-14 `press_release`; 8-K 2026-10-13 `press_release`
#### How did NVIDIA's revenue change in its latest quarter?
Revenue to find: $115,844M.
|---|---|---|---|
Asked 3 times: answered 3, partial 0, insufficient 0, no model reply 0; states $115,844M in 3.
1. *answered*: In NVIDIA's latest reported quarter, the third quarter of fiscal 2027 (ended October 25, 2026), total revenue reached $115.8 billion. This represents a 20% increase from the previous quarter's revenue of $96.2 billion and a 103% increase compared to $57.0 billion in the prior year's third quarter. Driven by strong demand, Data Center revenue grew to $107.6 billion, up 21% sequentially and 110% year-over-year.
   Cited: 8-K 2026-11-17 `press_release`
2. *answered*: In NVIDIA's latest quarter reported in the provided filings (Q3 Fiscal 2027, ended October 25, 2026), total revenue grew to $115.8 billion, representing a 20% increase sequentially from the previous quarter ($96.2 billion) and a 103% increase year-over-year from Q3 Fiscal 2026 ($57.0 billion). Data Center revenue reached $107.6 billion, up 21% quarter-over-quarter and up 110% year-over-year.
   Cited: 8-K 2026-11-17 `press_release`
3. *answered*: In NVIDIA's latest reported quarter (Third Quarter Fiscal 2027, ended October 25, 2026), total revenue reached $115.8 billion. This represents an increase of 20% from the previous quarter's revenue of $96.2 billion and a 103% increase from $57.0 billion in the same period a year ago. Within total revenue, Data Center revenue for the quarter was $107.6 billion, up 21% sequentially and up 110% year-over-year.
   Cited: 8-K 2026-11-17 `press_release`
#### How did Meta's revenue change in its latest quarter?
Revenue to find: $64,601M.
|---|---|---|---|
Asked 3 times: answered 2, partial 0, insufficient 0, no model reply 1; states $64,601M in 2.
1. *answered*: In Meta's latest reported quarter (Q3 2026, ended September 30, 2026), revenue reached $64,601 million ($64.60 billion), an increase of 26% year-over-year compared to $51,242 million in Q3 2025. Foreign exchange rates had an unfavorable impact of $113 million on revenue for the quarter, meaning revenue on a constant currency basis would have been $64.71 billion. Sequentially, revenue increased from the $60,801 million reported in Q2 2026.
   Cited: 10-Q 2026-10-22 `mdna`; 8-K 2026-07-29 `press_release`; 8-K 2026-10-21 `press_release`
2. *answered*: In Meta's latest reported quarter (Q3 2026, ended September 30, 2026), revenue was $64,601 million ($64.601 billion), representing a 26% increase year-over-year compared to $51,242 million in Q3 2025. On a constant currency basis, Q3 2026 total revenue would have been $64.71 billion, which is $113 million higher than reported revenue, due to unfavorable foreign exchange rate impacts. Sequentially, revenue increased from $60,801 million in Q2 2026 to $64,601 million in Q3 2026.
   Cited: 10-Q 2026-10-22 `mdna`; 8-K 2026-07-29 `press_release`; 8-K 2026-10-21 `press_release`
3. *no model reply*: I don't have enough information in the filings I've indexed to answer this.

### Answers, run 2 (09:13 UTC, 9 December; Groq)

#### How did Tesla's revenue change in its latest quarter?
Revenue to find: $28,046M.
|---|---|---|---|
Asked 3 times: answered 0, partial 0, insufficient 3, no model reply 0; states $28,046M in 0.
1. *insufficient*: The provided excerpts do not contain specific information about Tesla's revenue amount or how it changed in the latest quarter.
2. *insufficient*: The provided excerpts do not include Tesla's revenue amount or its change for the latest quarter, so the change cannot be determined from the available information.
3. *insufficient*: The provided excerpts do not contain enough information to determine how Tesla's revenue changed in its latest quarter.
#### How did Google's revenue change in its latest quarter?
Revenue to find: $127,577M.
|---|---|---|---|
Asked 3 times: answered 3, partial 0, insufficient 0, no model reply 0; states $127,577M in 3.
1. *answered*: In the most recent quarter (Alphabet’s third quarter of 2026, ended September 30, 2026), consolidated revenue rose 25% year‑over‑year to approximately $127.6 billion.
   Cited: 8-K 2026-10-28 `press_release`
2. *answered*: In the most recent quarter reported – Alphabet’s third quarter of 2026 – consolidated revenue rose 25% year‑over‑year to $127.6 billion.
   Cited: 8-K 2026-10-28 `press_release`
3. *answered*: In the most recent quarter (Alphabet’s third quarter of 2026, ended September 30, 2026) consolidated revenue grew 25% year‑over‑year to $127.6 billion.
   Cited: 8-K 2026-10-28 `press_release`
#### How did JPMorgan's revenue change in its latest quarter?
Revenue to find: $50,172M.
|---|---|---|---|
Asked 3 times: answered 3, partial 0, insufficient 0, no model reply 0; states $50,172M in 3.
1. *answered*: JPMorgan’s reported revenue fell in its most recent quarter, dropping from $57.3 billion in the second quarter of 2026 to $50.2 billion in the third quarter of 2026 – a decline of roughly $7.1 billion (about 12%).
   Cited: 8-K 2026-07-14 `press_release`; 8-K 2026-10-13 `press_release`
2. *answered*: In its latest reported quarter (the third quarter of 2026), JPMorgan's revenue fell to $50.2 billion, down from $57.3 billion in the prior quarter (second quarter of 2026). This represents a decline of roughly $7.1 billion, or about a 12% decrease.
   Cited: 8-K 2026-07-14 `press_release`; 8-K 2026-10-13 `press_release`
3. *answered*: JPMorgan’s reported revenue fell in its most recent quarter. The firm reported $57.3 billion of revenue for the second quarter of 2026 (see chunk 20175), but only $50.2 billion for the third quarter of 2026 (see chunk 20200), a decline of roughly $7 billion (about a 12‑13% drop quarter‑over‑quarter.)
   Cited: 8-K 2026-07-14 `press_release`; 8-K 2026-10-13 `press_release`
#### How did NVIDIA's revenue change in its latest quarter?
Revenue to find: $115,844M.
|---|---|---|---|
Asked 3 times: answered 3, partial 0, insufficient 0, no model reply 0; states $115,844M in 3.
1. *answered*: In its latest quarter (the third quarter of fiscal 2027), NVIDIA reported revenue of $115.8 billion, which was up 20 % from the prior quarter and up 103 % from a year earlier.
   Cited: 8-K 2026-11-17 `press_release`
2. *answered*: NVIDIA reported revenue of $115.8 billion for its most recent quarter (Q3 FY 2027), a 20% increase versus the prior quarter and up 103% versus a year earlier.
   Cited: 8-K 2026-11-17 `press_release`
3. *answered*: In its most recent quarter (the third quarter of fiscal 2027), NVIDIA reported revenue of $115.8 billion, which represents a 20% increase over the prior quarter and a 103% increase year‑over‑year.
   Cited: 8-K 2026-11-17 `press_release`
#### How did Meta's revenue change in its latest quarter?
Revenue to find: $64,601M.
|---|---|---|---|
Asked 3 times: answered 3, partial 0, insufficient 0, no model reply 0; states $64,601M in 3.
1. *answered*: Meta's revenue rose sharply in its most recent quarter, the third quarter of 2026, increasing 26% year‑over‑year to $64.6 billion (reported as $64,601 million).
   Cited: 8-K 2026-10-21 `press_release`
2. *answered*: Meta's revenue rose to $64.6 billion in the third quarter of 2026, representing a 26 % increase compared with the same quarter a year earlier.
   Cited: 8-K 2026-10-21 `press_release`
3. *answered*: Meta’s revenue grew in its most recent quarter (the third quarter of 2026). Revenue was $64.6 billion, up 26 % from $51.2 billion a year earlier.
   Cited: 8-K 2026-10-21 `press_release`

### Dashboard examples, after

```
answered, answered, answered   What are Apple's main competitive risks?
answered, answered, answered   How did Amazon's net sales change in its latest quarter?
answered, answered, answered   Are there any ongoing legal proceedings at JPMorgan?
answered, answered, answered   What are the biggest risks management describes? [AAPL]
exit 0
```
