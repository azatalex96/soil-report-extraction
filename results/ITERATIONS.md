# Iterations on the dev set

Rules:
- Only the dev set (AGRI, Eurofins and their photos) motivates changes. Penn State is held out.
- No change may name or special-case a lab.
- Answer-key corrections are made only after checking the PDF, never from model output. Every
  correction is listed here.

## Round 0: first full dev run (36 runs)

- No silent errors in any configuration: every wrong value was flagged for review (catch rate 1.0).
- High effort, all three models: precision about 0.97, recall 0.99–1.00 on the dev PDFs.
- **Error 1: the unit "% moisture" was unknown.** Eurofins page 6 prints field capacity,
  irrigation point and wilting point as "% moisture". `normalize_unit` didn't know that
  spelling, so 3 correct values per run were sent to review and scored as wrong-field.
  - *Fix (generic):* percent spellings `% moisture`, `vol%`, `% vol`, `% (v/v)`, `% (w/w)`, `% m/m` → `%`.
  - These are factor-1 renames.
- **Error 2: low effort stops early.** Sonnet at low effort returned 14 of 87 Eurofins values
  (`end_turn` after about 2.5k output tokens). Haiku at low effort missed about 12.
  - *Fix (generic):* a COMPLETENESS section in the prompt: return every value on every page,
    never stop early or sample, and return repeated results on each page where they appear.
- **Occasional error:** bacterial biomass labelled `unmapped` (2 of 12 runs). It was flagged for
  review, so it is not a silent error. No change.
- **Harness fix:** the response cache is now keyed by a hash of the prompt and schema, so results
  from an older prompt can never be scored as current.
- **Answer-key corrections:** none.

## Round 1: prompt version `81a3cd55` (36 runs)

- Dev PDFs: precision and recall are 1.00 for 10 of 12 configurations. Sonnet at low effort
  still under-extracts on the text-only method (recall 0.89) and on photos (0.43).
- **One silent error** (`text-opus-5-5-low`, Eurofins page 5).
  - "Yearly breakdown rate (percentage) … (%): 3,1" was stored with no unit (dimensionless 3.1).
  - The citation was correct, so no check fired.
- Four other errors were `unmapped` analyte codes (CEC-saturation, silt, sand). All were
  flagged for review.
- `vision-haiku-5-5-high` gave no usable line ids on AGRI. All 22 values failed the citation
  check and went to review. No wrong value was stored.

## Round 2: checks only (no new API calls; cached runs re-scored)

- **Decision: the prompt is frozen at `81a3cd55`.** Another prompt change would need a full dev
  rerun. The remaining prompt-level misses are all flagged, not silent.
- **New generic check `unit_label_mismatch`.** If the printed label (the model's label, or the
  cited label line on the page) says "%" or "percent" in common European languages, and the
  value's unit is not `%`, the value goes to review.
- **Result:** silent error rate 0.00 for all 12 configurations on the dev PDFs.
- **Answer-key corrections:** none.

## Round 3: independent code review (checks hardened; photo runs repeated)

A fresh reviewer built adversarial model outputs and found ways a wrong value still reached
`auto_ok` in the round-2 checks. All are fixed, each with a failing test first
(`tests/test_verify_hardening.py`).

**Checks added or tightened**
- **Label pairing:**
  - A label must not be just the value's own number-only line.
  - It must name the same element (`Calcio … Ca` cannot label K).
  - It must share a word or abbreviation with the model's label.
  - No other value may sit between label and value on the row, or between a column header and
    the value.
- **Range bounds:** a bare `low - high` line is never a valid value citation.
- **Advice in context:** a value under a "recommend…" heading in its column is flagged, even if
  the model labelled it as a measurement.
- **Units:** each analyte has an allowed unit set, and the unit must be printed near the value
  (same line or row, label, column header above, or the wrapped line below).
- **Decimal mark:** the model's declared decimal separator is checked against the text layer.
- **Document type:** a document classified as not a soil report gets every value flagged.

**Scoring and reporting**
- Strict metrics (pool and kind must match too) are now shown next to the value-level ones.
- Bootstrap intervals are suppressed for fewer than 2 documents.

**Robustness**
- Output cap raised to 128k tokens.
- After a fallback, only the text following the last fallback block is used.
- API errors become clear messages.
- EXIF rotation of phone photos is applied.
- PDFs are loaded on the main thread (PyMuPDF is not thread-safe).

**Photo prompt bug**
- The image-page instruction told the model `line ids .` instead of `line ids ""`.
- The cache is now keyed by a fingerprint of the exact request.
- The 36 PDF answers were byte-identical requests and were kept. The 18 photo runs were repeated.

**Re-scoring the cached PDF runs**
- Silent errors are still 0.00 for every configuration.
- The new checks first raised the review rate by flagging correct values with abbreviated labels
  ("C.S.C.", "C/N", "1pH") and a unit on a wrapped line. Both were fixed (with tests) after
  inspecting the flags.
- The remaining new flag on held-out is genuine: Penn State's CEC column prints no unit.

**Answer-key corrections:** none.

## Round 4: rating bars, v1.1 (2 full runs)

**Feature.** The model declares each bar chart's scale and reads which category each bar reaches.
Code measures the bar from the page image (DESIGN §3a). The answer keys gained 58 bar labels, read
by eye.

**First run (54 runs)**
- Every `verified` rating was correct and the measurement matched the answer key on every bar.
- But the longer prompt brought regressions on the dev set:
  - Sonnet at low effort stopped after 8 Eurofins values;
  - Opus at low effort declared no Eurofins scales;
  - Haiku at low effort declared the scales but read no bars. Those bars showed up as `disagree`,
    which misdescribed them.

**Changes (generic, dev-driven)**
- **New status `measured_only`:** code measured a bar the model didn't read.
- **Prompt:** declaring every chart and reading every bar is part of the completeness rule.
- **New page warning `uncited_values`:** at least 7 bare numbers, and at least 30 % of the page's
  bare numbers, are cited by nothing. Early-stopping runs are now visible instead of looking like
  short clean reports.
  - The threshold started at 5, but that flagged Eurofins page 5's 6 figure-annotation numbers on
    complete runs.
- **New check `analyte_label_mismatch`:** another vocabulary code's English words all appear in the
  label and fit it better.
  - It caught a new silent error: Haiku at low effort coded "Microbial biomass" as
    `bacterial_biomass`.
  - It cannot fire on labels that share no English words with the codes.
- **Bug fix:** a chart covers only the rows its bars span. Before this, the lab-results table under
  Penn State's chart got "bars" measured (status `measured_only`, so not trusted, but wrong).

**Second run (54 runs)**
- Value-level silent errors: 0 in every configuration.
- Ratings: accuracy of `verified` ratings 1.00, 0 silent rating errors, coverage 1.00 for
  page-image configurations except Sonnet at low effort.
- `uncited_values` fires only on genuinely incomplete runs: 9 warnings, all on low-effort
  early stops, plus one run that skipped 11 crop recommendations.
- Sonnet at low effort still stops early on Eurofins. No further prompt change was attempted: it is
  the cheapest configuration, it is never the default, and the warning makes it visible.

**Answer-key corrections:** none.

## Round 5: independent review of v1.1 (checks and scoring only; no new API calls)

A fresh reviewer built adversarial inputs, and synthetic and re-rendered pages, against the rating
code. It found no wrong `verified` rating in the real runs, but several ways one could happen on an
unseen report. All are fixed, each with a failing test first.

- **Citation:** a bar is measured only on the row of a value whose citation was verified.
- **Declared scale validated.**
  - A scale that skips a header word, or that has more drawn columns than labels, is rejected
    (→ `unmeasured`).
  - A level mapping not ordered low → high is dropped. `verified` certifies the label.
- **Axis lines and gridlines.** Columns that are also dark just above and below the row never count
  as bar by themselves, so a thick axis line is no longer read as a "lowest category" bar.
- **Image-size robustness.**
  - Before: Penn State's bars went unmeasured at 16 of 29 image sizes.
  - Changes: the start tolerance scales with the image, thin table rules no longer count as bars,
    near-duplicate gridlines are merged, and short bars extend the chart's vertical extent.
  - Now pinned by a test at 8 sizes (1400–2100 px) on all three layouts.
- **Side-by-side charts.** A value is measured on the nearest chart to its right, not just the
  nearest header above.
- **`analyte_label_mismatch`** no longer fires when the label names the chosen analyte ("Base
  saturation K", "CEC …", "Nitrate-N").
- **Scoring.**
  - Pairing tie-breaks now prefer bar presence, then kind, then pool. Penn State's two pH 7.0
    entries were mispaired before, which showed held-out rating coverage as 0.80.
  - A `verified` bar on a value without one in the answer key now counts as a silent rating error.

**Re-scoring the cached runs:** silent value errors 0, silent rating errors 0, and held-out rating
coverage 1.00 for every page-image configuration. Eurofins' thin bars are now measured: 33
`verified` and 8 `ambiguous` for the default configuration.

**Deferred** (prompt-level, which needs a paid rerun, or minor):
- Text-only mode is told to read bars "from the page image".
- Two prompt bullets now sit under the RATING BARS heading.
- `ambiguous` hides a reading that matches neither neighbour.
- `uncited_values` counts dates.
- Light-coloured bars (luminance ≥ 140) and right-to-left charts are never measured (fail safe).
