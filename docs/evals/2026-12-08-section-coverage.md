# Section coverage before and after (2026-12-08)

What changed ([decision #42](../decisions.md)): inline XBRL's hidden header is no
longer read as text, cross-references on their own lines no longer start
sections, and a very long stretch behind an untracked Item is kept as `other`.
Only the affected tickers (AAPL, JPM, NVDA, UNH, V) were rebuilt.

This measures how much text reaches a section. It says nothing about whether
retrieval or answers got better.

## How to reproduce

```bash
docker compose exec worker python -m filingsage.cli audit-coverage
```

The "before" output is that command at commit `4bfd7c0`; the "after" output is
the current parser. Both ran on the same 57 10-K and 10-Q files.

## Read the percentages with care

The hidden header used to be counted in each document's length. Removing it
raises the percentage even where not one more character is indexed. The
character columns are the like-for-like comparison.

| Ticker | Indexed % before | Indexed % after | Chars under a named section, before → after | Under `other`, after (approx.) |
|---|---|---|---|---|
| AAPL | 78.1% | 86.4% | 680,365 → 680,365 | 0 |
| AMZN | 82.9% | 93.2% | 965,181 → 965,181 | 0 |
| GOOGL | 74.9% | 90.0% | 959,697 → 959,697 | 0 |
| JPM | 4.3% | 97.9% | 164,627 → 164,627 | 2,758,000 |
| META | 90.1% | 93.9% | 2,645,428 → 2,645,428 | 0 |
| MSFT | 82.0% | 93.0% | 1,707,531 → 1,707,531 | 0 |
| NVDA | 71.6% | 91.2% | 719,081 → 719,081 | 104,000 |
| TSLA | 78.8% | 92.0% | 932,769 → 932,769 | 0 |
| UNH | 72.0% | 87.5% | 605,416 → 605,442 | 0 |
| V | 83.8% | 90.7% | 1,071,096 → 1,051,038 | 0 |

- **JPM** is the real change: its text is now searchable, but almost all of it as
  `other`, not as MD&A or financial statements.
- **NVDA**: the 10-K's financial statements are now searchable, as `other`.
- **UNH** and **V**: text moved between named sections. In the latest Visa 10-K
  the MD&A section went from 2,450 to 49,863 characters.
- **V** lost some named-section text: Item 1C (cybersecurity) and part of Item
  9A were indexed only because false headings had filed them under risk factors
  and financial statements. Neither item is tracked for any company.
- **AAPL, AMZN, GOOGL, META, MSFT, TSLA**: no change in what is indexed under a
  section.

## Index size

| | Before | After |
|---|---|---|
| Chunks, all companies | 7,402 | 9,439 |
| JPM chunks | 167 | 2,199 (2,032 of them `other`) |
| NVDA chunks | 520 | 592 (72 `other`) |
| V chunks | 808 | 742 |

The rebuild of the five tickers (118 filings) took 14.0 minutes with the default
batches, 0 skipped and 0 failed. Qdrant held 9,439 points afterwards.

## Raw output: before

```text
Every filing (57). 'short' = under 500 characters.

ticker form  filed      accession             doc chars    tracked tracked% indexed%  expected sections
AAPL   10-Q  2025-05-02 0000320193-25-000057     82,133     64,190    78.2%    78.2%  short market
AAPL   10-Q  2025-08-01 0000320193-25-000073     70,695     52,348    74.0%    74.0%  short market
AAPL   10-K  2025-10-31 0000320193-25-000079    218,631    170,379    77.9%    77.9%  -
AAPL   10-Q  2026-01-30 0000320193-26-000006     65,345     47,884    73.3%    73.3%  short market,risk
AAPL   10-Q  2026-05-01 0000320193-26-000013     95,792     76,327    79.7%    79.7%  short market
AAPL   10-Q  2026-07-31 0000320193-26-000020     94,043     73,532    78.2%    78.2%  short market
AAPL   10-K  2026-11-03 0000320193-26-000026    244,882    195,705    79.9%    79.9%  -
AMZN   10-Q  2025-10-31 0001018724-25-000123    201,134    170,904    85.0%    85.0%  short legal
AMZN   10-K  2026-02-06 0001018724-26-000004    310,615    249,192    80.2%    80.2%  short legal
AMZN   10-Q  2026-04-30 0001018724-26-000014    197,559    169,559    85.8%    85.8%  short legal
AMZN   10-Q  2026-07-31 0001018724-26-000026    221,579    185,261    83.6%    83.6%  short legal
AMZN   10-Q  2026-10-30 0001018724-26-000040    233,187    190,265    81.6%    81.6%  short legal
GOOGL  10-Q  2025-10-30 0001652044-25-000091    193,599    139,354    72.0%    72.0%  short market,legal
GOOGL  10-K  2026-02-05 0001652044-26-000018    380,519    298,083    78.3%    78.3%  short legal
GOOGL  10-Q  2026-04-30 0001652044-26-000048    184,534    137,361    74.4%    74.4%  short market,legal
GOOGL  10-Q  2026-07-23 0001652044-26-000071    247,891    180,486    72.8%    72.8%  short market,legal
GOOGL  10-Q  2026-10-29 0001652044-26-000084    275,200    204,413    74.3%    74.3%  short market,legal
JPM    10-K  2026-02-13 0001628280-26-008131  1,396,023    154,807    11.1%    11.1%  short mdna,market,statements,legal
JPM    10-Q  2026-05-01 0001628280-26-029344    733,118      3,257     0.4%     0.4%  missing market; short legal,risk
JPM    10-Q  2026-08-06 0001628280-26-054343    839,020      3,270     0.4%     0.4%  missing market; short legal,risk
JPM    10-Q  2026-11-03 0001628280-26-069523    850,716      3,293     0.4%     0.4%  missing market; short legal,risk
META   10-Q  2025-05-01 0001326801-25-000054    368,115    332,873    90.4%    90.4%  short market
META   10-Q  2025-07-31 0001628280-25-036791    383,951    347,848    90.6%    90.6%  -
META   10-Q  2025-10-30 0001628280-25-047240    400,224    362,473    90.6%    90.6%  -
META   10-K  2026-01-29 0001628280-26-003942    532,708    466,698    87.6%    87.6%  -
META   10-Q  2026-04-30 0001628280-26-028526    399,069    363,565    91.1%    91.1%  short market
META   10-Q  2026-07-30 0001628280-26-050705    416,371    375,910    90.3%    90.3%  short market
META   10-Q  2026-10-22 0001628280-26-066773    434,826    396,061    91.1%    91.1%  short market
MSFT   10-Q  2025-01-29 0000950170-25-010491    237,788    198,446    83.5%    83.5%  short legal
MSFT   10-Q  2025-04-30 0000950170-25-061046    240,848    199,720    82.9%    82.9%  short legal
MSFT   10-K  2025-07-30 0000950170-25-100235    345,955    269,490    77.9%    77.9%  short legal
MSFT   10-Q  2025-10-29 0001193125-25-256321    209,161    177,780    85.0%    85.0%  short legal
MSFT   10-Q  2026-01-28 0001193125-26-027207    232,810    193,445    83.1%    83.1%  short legal
MSFT   10-Q  2026-04-29 0001193125-26-191507    236,917    196,441    82.9%    82.9%  short legal
MSFT   10-K  2026-07-29 0001193125-26-323660    356,230    280,215    78.7%    78.7%  short legal
MSFT   10-Q  2026-10-28 0001193125-26-436133    222,534    191,994    86.3%    86.3%  short legal
NVDA   10-Q  2025-08-27 0001045810-25-000209    149,513    120,266    80.4%    80.4%  short legal
NVDA   10-Q  2025-11-19 0001045810-25-000230    167,608    138,648    82.7%    82.7%  short legal
NVDA   10-K  2026-02-25 0001045810-26-000021    357,307    201,802    56.5%    56.5%  short statements,legal
NVDA   10-Q  2026-05-20 0001045810-26-000052    156,122    123,804    79.3%    79.3%  short legal
NVDA   10-Q  2026-08-26 0001045810-26-000075    173,621    134,561    77.5%    77.5%  short legal
TSLA   10-Q  2025-07-24 0001628280-25-035806    140,140    106,620    76.1%    76.1%  short legal
TSLA   10-Q  2025-10-23 0001628280-25-045968    151,644    116,795    77.0%    77.0%  short legal
TSLA   10-K  2026-01-29 0001628280-26-003952    429,106    358,296    83.5%    83.5%  short legal
TSLA   10-Q  2026-04-23 0001628280-26-026673    145,401    109,116    75.0%    75.0%  short legal,risk
TSLA   10-Q  2026-07-23 0001628280-26-049270    151,483    116,062    76.6%    76.6%  short legal,risk
TSLA   10-Q  2026-10-22 0001628280-26-066775    165,399    125,880    76.1%    76.1%  short legal,risk
UNH    10-Q  2025-10-28 0000731766-25-000305    116,485     78,395    67.3%    67.3%  short legal
UNH    10-K  2026-03-02 0000731766-26-000062    370,341    278,295    75.1%    75.1%  short legal
UNH    10-Q  2026-05-05 0000731766-26-000127    103,623     75,572    72.9%    72.9%  short legal
UNH    10-Q  2026-08-10 0000731766-26-000197    125,236     86,218    68.8%    68.8%  short legal
UNH    10-Q  2026-11-03 0000731766-26-000266    125,588     86,936    69.2%    69.2%  short legal
V      10-K  2025-11-06 0001403161-25-000089    457,415    395,213    86.4%    86.4%  short legal
V      10-Q  2026-01-30 0001403161-26-000045    100,321     76,230    76.0%    76.0%  short market,legal,risk
V      10-Q  2026-04-29 0001403161-26-000079    125,961     96,545    76.6%    76.6%  short market,legal,risk
V      10-Q  2026-07-29 0001403161-26-000104    133,980    105,192    78.5%    78.5%  short market,legal,risk
V      10-K  2026-11-05 0001403161-26-000134    460,165    397,916    86.5%    86.5%  short legal

Per ticker (characters pooled across its filings)

ticker filings    doc chars      tracked tracked% indexed%  with a section missing
AAPL         7      871,521      680,365    78.1%    78.1%                       0
AMZN         5    1,164,074      965,181    82.9%    82.9%                       0
GOOGL        5    1,281,743      959,697    74.9%    74.9%                       0
JPM          4    3,818,877      164,627     4.3%     4.3%                       3
META         7    2,935,264    2,645,428    90.1%    90.1%                       0
MSFT         8    2,082,243    1,707,531    82.0%    82.0%                       0
NVDA         5    1,004,171      719,081    71.6%    71.6%                       0
TSLA         6    1,183,173      932,769    78.8%    78.8%                       0
UNH          5      841,273      605,416    72.0%    72.0%                       0
V            5    1,277,842    1,071,096    83.8%    83.8%                       0

Worst 15 by indexed %

ticker form  filed      accession             doc chars    tracked tracked% indexed%  expected sections
JPM    10-Q  2026-11-03 0001628280-26-069523    850,716      3,293     0.4%     0.4%  missing market; short legal,risk
JPM    10-Q  2026-08-06 0001628280-26-054343    839,020      3,270     0.4%     0.4%  missing market; short legal,risk
JPM    10-Q  2026-05-01 0001628280-26-029344    733,118      3,257     0.4%     0.4%  missing market; short legal,risk
JPM    10-K  2026-02-13 0001628280-26-008131  1,396,023    154,807    11.1%    11.1%  short mdna,market,statements,legal
NVDA   10-K  2026-02-25 0001045810-26-000021    357,307    201,802    56.5%    56.5%  short statements,legal
UNH    10-Q  2025-10-28 0000731766-25-000305    116,485     78,395    67.3%    67.3%  short legal
UNH    10-Q  2026-08-10 0000731766-26-000197    125,236     86,218    68.8%    68.8%  short legal
UNH    10-Q  2026-11-03 0000731766-26-000266    125,588     86,936    69.2%    69.2%  short legal
GOOGL  10-Q  2025-10-30 0001652044-25-000091    193,599    139,354    72.0%    72.0%  short market,legal
GOOGL  10-Q  2026-07-23 0001652044-26-000071    247,891    180,486    72.8%    72.8%  short market,legal
UNH    10-Q  2026-05-05 0000731766-26-000127    103,623     75,572    72.9%    72.9%  short legal
AAPL   10-Q  2026-01-30 0000320193-26-000006     65,345     47,884    73.3%    73.3%  short market,risk
AAPL   10-Q  2025-08-01 0000320193-25-000073     70,695     52,348    74.0%    74.0%  short market
GOOGL  10-Q  2026-10-29 0001652044-26-000084    275,200    204,413    74.3%    74.3%  short market,legal
GOOGL  10-Q  2026-04-30 0001652044-26-000048    184,534    137,361    74.4%    74.4%  short market,legal
```

## Raw output: after

```text
Every filing (57). 'short' = under 500 characters.

ticker form  filed      accession             doc chars    tracked tracked% indexed%  expected sections
AAPL   10-Q  2025-05-02 0000320193-25-000057     70,842     64,190    90.6%    90.6%  short market
AAPL   10-Q  2025-08-01 0000320193-25-000073     59,091     52,348    88.6%    88.6%  short market
AAPL   10-K  2025-10-31 0000320193-25-000079    204,792    170,379    83.2%    83.2%  -
AAPL   10-Q  2026-01-30 0000320193-26-000006     56,200     47,884    85.2%    85.2%  short market,risk
AAPL   10-Q  2026-05-01 0000320193-26-000013     83,834     76,327    91.0%    91.0%  short market
AAPL   10-Q  2026-07-31 0000320193-26-000020     81,966     73,532    89.7%    89.7%  short market
AAPL   10-K  2026-11-03 0000320193-26-000026    231,027    195,705    84.7%    84.7%  -
AMZN   10-Q  2025-10-31 0001018724-25-000123    179,910    170,904    95.0%    95.0%  short legal
AMZN   10-K  2026-02-06 0001018724-26-000004    281,763    249,192    88.4%    88.4%  short legal
AMZN   10-Q  2026-04-30 0001018724-26-000014    177,288    169,559    95.6%    95.6%  short legal
AMZN   10-Q  2026-07-31 0001018724-26-000026    193,670    185,261    95.7%    95.7%  short legal
AMZN   10-Q  2026-10-30 0001018724-26-000040    203,124    190,265    93.7%    93.7%  short legal
GOOGL  10-Q  2025-10-30 0001652044-25-000091    155,334    139,354    89.7%    89.7%  short market,legal
GOOGL  10-K  2026-02-05 0001652044-26-000018    340,930    298,083    87.4%    87.4%  short legal
GOOGL  10-Q  2026-04-30 0001652044-26-000048    151,418    137,361    90.7%    90.7%  short market,legal
GOOGL  10-Q  2026-07-23 0001652044-26-000071    198,610    180,486    90.9%    90.9%  short market,legal
GOOGL  10-Q  2026-10-29 0001652044-26-000084    220,218    204,413    92.8%    92.8%  short market,legal
JPM    10-K  2026-02-13 0001628280-26-008131  1,162,830    154,807    13.3%    98.0%  short mdna,market,statements,legal
JPM    10-Q  2026-05-01 0001628280-26-029344    559,571      3,257     0.6%    97.9%  missing market; short legal,risk
JPM    10-Q  2026-08-06 0001628280-26-054343    624,901      3,270     0.5%    98.0%  missing market; short legal,risk
JPM    10-Q  2026-11-03 0001628280-26-069523    636,513      3,293     0.5%    97.8%  missing market; short legal,risk
META   10-Q  2025-05-01 0001326801-25-000054    355,221    332,873    93.7%    93.7%  short market
META   10-Q  2025-07-31 0001628280-25-036791    368,209    347,848    94.5%    94.5%  -
META   10-Q  2025-10-30 0001628280-25-047240    382,938    362,473    94.7%    94.7%  -
META   10-K  2026-01-29 0001628280-26-003942    512,990    466,698    91.0%    91.0%  -
META   10-Q  2026-04-30 0001628280-26-028526    384,736    363,565    94.5%    94.5%  short market
META   10-Q  2026-07-30 0001628280-26-050705    396,758    375,910    94.7%    94.7%  short market
META   10-Q  2026-10-22 0001628280-26-066773    415,289    396,061    95.4%    95.4%  short market
MSFT   10-Q  2025-01-29 0000950170-25-010491    205,163    198,446    96.7%    96.7%  short legal
MSFT   10-Q  2025-04-30 0000950170-25-061046    207,585    199,720    96.2%    96.2%  short legal
MSFT   10-K  2025-07-30 0000950170-25-100235    311,962    269,490    86.4%    86.4%  short legal
MSFT   10-Q  2025-10-29 0001193125-25-256321    184,508    177,780    96.4%    96.4%  short legal
MSFT   10-Q  2026-01-28 0001193125-26-027207    201,062    193,445    96.2%    96.2%  short legal
MSFT   10-Q  2026-04-29 0001193125-26-191507    204,660    196,441    96.0%    96.0%  short legal
MSFT   10-K  2026-07-29 0001193125-26-323660    322,093    280,215    87.0%    87.0%  short legal
MSFT   10-Q  2026-10-28 0001193125-26-436133    198,892    191,994    96.5%    96.5%  short legal
NVDA   10-Q  2025-08-27 0001045810-25-000209    132,386    120,266    90.8%    90.8%  short legal
NVDA   10-Q  2025-11-19 0001045810-25-000230    150,269    138,648    92.3%    92.3%  short legal
NVDA   10-K  2026-02-25 0001045810-26-000021    337,154    201,802    59.9%    90.7%  short statements,legal
NVDA   10-Q  2026-05-20 0001045810-26-000052    135,357    123,804    91.5%    91.5%  short legal
NVDA   10-Q  2026-08-26 0001045810-26-000075    147,117    134,561    91.5%    91.5%  short legal
TSLA   10-Q  2025-07-24 0001628280-25-035806    114,556    106,620    93.1%    93.1%  short legal
TSLA   10-Q  2025-10-23 0001628280-25-045968    124,756    116,795    93.6%    93.6%  short legal
TSLA   10-K  2026-01-29 0001628280-26-003952    394,774    358,296    90.8%    90.8%  short legal
TSLA   10-Q  2026-04-23 0001628280-26-026673    121,815    109,116    89.6%    89.6%  short legal,risk
TSLA   10-Q  2026-07-23 0001628280-26-049270    123,638    116,062    93.9%    93.9%  short legal,risk
TSLA   10-Q  2026-10-22 0001628280-26-066775    134,873    125,880    93.3%    93.3%  short legal,risk
UNH    10-Q  2025-10-28 0000731766-25-000305     87,405     78,395    89.7%    89.7%  short legal
UNH    10-K  2026-03-02 0000731766-26-000062    328,836    278,321    84.6%    84.6%  short legal
UNH    10-Q  2026-05-05 0000731766-26-000127     84,668     75,572    89.3%    89.3%  short legal
UNH    10-Q  2026-08-10 0000731766-26-000197     95,396     86,218    90.4%    90.4%  short legal
UNH    10-Q  2026-11-03 0000731766-26-000266     95,718     86,936    90.8%    90.8%  short legal
V      10-K  2025-11-06 0001403161-25-000089    427,834    385,467    90.1%    90.1%  short legal
V      10-Q  2026-01-30 0001403161-26-000045     83,002     76,259    91.9%    91.9%  short market,legal,risk
V      10-Q  2026-04-29 0001403161-26-000079    103,612     96,574    93.2%    93.2%  short market,legal,risk
V      10-Q  2026-07-29 0001403161-26-000104    112,958    105,221    93.2%    93.2%  short market,legal,risk
V      10-K  2026-11-05 0001403161-26-000134    431,351    387,517    89.8%    89.8%  short legal

Per ticker (characters pooled across its filings)

ticker filings    doc chars      tracked tracked% indexed%  with a section missing
AAPL         7      787,752      680,365    86.4%    86.4%                       0
AMZN         5    1,035,755      965,181    93.2%    93.2%                       0
GOOGL        5    1,066,510      959,697    90.0%    90.0%                       0
JPM          4    2,983,815      164,627     5.5%    97.9%                       3
META         7    2,816,141    2,645,428    93.9%    93.9%                       0
MSFT         8    1,835,925    1,707,531    93.0%    93.0%                       0
NVDA         5      902,283      719,081    79.7%    91.2%                       0
TSLA         6    1,014,412      932,769    92.0%    92.0%                       0
UNH          5      692,023      605,442    87.5%    87.5%                       0
V            5    1,158,757    1,051,038    90.7%    90.7%                       0

Worst 15 by indexed %

ticker form  filed      accession             doc chars    tracked tracked% indexed%  expected sections
AAPL   10-K  2025-10-31 0000320193-25-000079    204,792    170,379    83.2%    83.2%  -
UNH    10-K  2026-03-02 0000731766-26-000062    328,836    278,321    84.6%    84.6%  short legal
AAPL   10-K  2026-11-03 0000320193-26-000026    231,027    195,705    84.7%    84.7%  -
AAPL   10-Q  2026-01-30 0000320193-26-000006     56,200     47,884    85.2%    85.2%  short market,risk
MSFT   10-K  2025-07-30 0000950170-25-100235    311,962    269,490    86.4%    86.4%  short legal
MSFT   10-K  2026-07-29 0001193125-26-323660    322,093    280,215    87.0%    87.0%  short legal
GOOGL  10-K  2026-02-05 0001652044-26-000018    340,930    298,083    87.4%    87.4%  short legal
AMZN   10-K  2026-02-06 0001018724-26-000004    281,763    249,192    88.4%    88.4%  short legal
AAPL   10-Q  2025-08-01 0000320193-25-000073     59,091     52,348    88.6%    88.6%  short market
UNH    10-Q  2026-05-05 0000731766-26-000127     84,668     75,572    89.3%    89.3%  short legal
TSLA   10-Q  2026-04-23 0001628280-26-026673    121,815    109,116    89.6%    89.6%  short legal,risk
UNH    10-Q  2025-10-28 0000731766-25-000305     87,405     78,395    89.7%    89.7%  short legal
AAPL   10-Q  2026-07-31 0000320193-26-000020     81,966     73,532    89.7%    89.7%  short market
GOOGL  10-Q  2025-10-30 0001652044-25-000091    155,334    139,354    89.7%    89.7%  short market,legal
V      10-K  2026-11-05 0001403161-26-000134    431,351    387,517    89.8%    89.8%  short legal
```
