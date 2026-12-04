---
title: Link budget verification
docno: TR-2026-0142
date: 2026-11-28
revisions:
  - {rev: A, date: 2026-10-02, text: First issue}
---

# Introduction {#sec:intro}

Text with **bold**, *italic*, `code`, a citation [@iec61000-4-2], a cross-reference
to @fig:gain and @tbl:meas[page], inline math $f_c$, a field {=gain_db:.1f} dB, costs $5 and $10.
Mail me at a@b.com, see [@smith2020, p. 4; @doe] and @knuth84. [Under]{.underline} ~~gone~~.

```python {#code:load show=output}
import numpy as np
gain_db = 20 * np.log10(abs(s21)).max()
```

```python {#fig:gain show=output caption="Measured gain versus frequency."}
plot_gain(s)
```

::: figure {#fig:setup}
![bench](asset:3f2a9c){width=80%}
Test setup on the bench.
:::

::: grid {#fig:pcb cols=2}
![Top side](asset:aa01)
![Bottom side](asset:aa02)

Board photos.
:::

::: sheet {#tbl:budget src=workbook:7c1d range="Results!A1:F30" as=table}
Link budget.
:::

::: measurement {#tbl:meas mode=protocol}
| Parameter | Unit | Min | Measured |
|---|:-:|---|--:|
| Gain | dB | 18 | 19.6 |
:::

$$ P_r = P_t + G_t + G_r - L_{fs} $$ {#eq:friis}

- [ ] check cables
- [x] calibrate

1. one
2. two

[TOC]

::: bibliography
:::

::: weird {.x a=1}
Kept *as is*.
:::
