# soilx: soil lab report extraction

A grower uploads a soil lab report (PDF or photo). `soilx` proposes every measurement as a
structured value with a link to where it came from on the page, and keeps the lab's advice
separate. Code checks every value against the page before it is trusted, and anything it cannot
verify goes to review. No check is perfect; see "How to read this" for what the checks do and
don't catch.

- **Design (models, schema, test set, metrics, production):** [DESIGN.md](DESIGN.md)
- **Results:** [results/RESULTS.md](results/RESULTS.md), and how they evolved in
  [results/ITERATIONS.md](results/ITERATIONS.md)
- **AI tools and workflow:** [AI_TOOLS.md](AI_TOOLS.md)

## Run it

Requirements: Python ≥ 3.12 and an Anthropic API key.

```bash
python -m venv .venv
# Windows:      .venv\Scripts\activate
#               (PowerShell says "running scripts is disabled"? run once:
#                Set-ExecutionPolicy -Scope CurrentUser RemoteSigned)
# macOS/Linux:  source .venv/bin/activate
pip install -e ".[dev]"
echo ANTHROPIC_API_KEY=sk-ant-... > .env      # or export ANTHROPIC_API_KEY
```

**Extract one report.** Give it one PDF, or one or more photos of the pages in order:

```bash
soilx extract reports/agri-italia/AGRI-2022-A6-redacted.pdf
#   AGRI 2000 ITALIA: 22 measurements (22 auto_ok, 0 needs_review), 0 advice, 0 issues, cost $0.1434 -> AGRI-2022-A6-redacted.proposal.json

soilx extract page1.jpg page2.jpg -o report.json --model claude-haiku-5-5 --effort low
soilx extract "C:\path with spaces\report.pdf"     # quote paths that contain spaces
soilx extract --help                                # all options
```

Defaults: `--method vision --model claude-opus-5-5 --effort high`. Other options: `--method text`
(the text-only baseline) and `--pages 1,7`.

**Re-run the evaluation.**

```bash
soilx eval                  # all 12 configurations × 6 datasets; scores against eval/gold/
soilx eval --dry-run        # planned runs + estimated cost, no API calls
soilx eval --split heldout --config vision-haiku-5-5-low
```

- The model responses behind every number in RESULTS.md are in `results/cache/`, so
  `soilx eval` reproduces RESULTS.md **without API calls**.
- `--force` re-queries the API.
- Cached answers are keyed by a fingerprint of the exact request (prompt, schema, page text,
  image bytes, effort). Any change to what the model would see triggers a fresh call.

**Tests.**

```bash
pytest              # 214 offline tests
pytest -m live      # 1 live API call (Haiku)
```

## What the output looks like

One `Proposal` JSON per report (schema in DESIGN.md §2, Pydantic models in `src/soilx/schema.py`).
An abridged example:

```jsonc
{ "report": {"lab_name": "AGRI 2000 ITALIA", "language": "it", "input_kind": "pdf_text", "decimal_separator": ",", ...},
  "measurements": [{   // from results/outputs/vision-opus-5-5-high/agri-2022-a6.json
      "analyte": "K", "analyte_label": "Potassio sc. K", "pool": "exchangeable", "kind": "measured",
      "method": {"raw": "Potassio-Calcio -Magnesio Sodio scam. Ext Cl.Bario Assorbimento Atomico", "code": "bacl2"},
      "value": {"raw": "440", "number": 440.0, "qualifier": "=", "indicative": false},
      "unit":  {"raw": "ppm", "normalized": "mg/kg"},
      "source": {"page": 1, "value_line_ids": ["p1:L47"], "label_line_ids": ["p1:L70"],
                 "bbox": [0.079, 0.497, 0.365, 0.514], "quote": "440", "grounding": "verified"},
      "lab_reference": {"range_raw": null, ...,
                        "bar": {"label": "M.ALTO", "level": "very_high", "position": 1.0,
                                "measured_label": "M.ALTO", "neighbour_label": null, "status": "verified"}},
      "review": {"status": "auto_ok", "reasons": []} }],
  "advice": [ ... ],   // recommendations, never mixed into measurements
  "issues": [ ... ] }  // e.g. texture fractions that don't sum to 100 %, values left uncited

// a bar on a category boundary (AGRI manganese):
//   "bar": {"label": "NORMALE", "level": "optimum", "position": 0.399,
//           "measured_label": "NORMALE", "neighbour_label": "BASSO", "status": "ambiguous"}
```

`review.reasons` lists every check that failed:
- **citation and pairing:** `citation_failed`, `label_misaligned`, `label_not_cited`, `image_only`, `bad_page`
- **units and values:** `unknown_unit`, `unit_not_allowed`, `unit_not_on_page`, `unit_label_mismatch`,
  `implausible`, `unparseable_value`, `duplicate_conflict`, `decimal_separator_doubt`
- **scope:** `possible_advice`, `unmapped_analyte`, `analyte_label_mismatch`, `not_soil_report`

`lab_reference.bar.status` (rating bars) is separate from the value's review status: `verified`,
`ambiguous`, `disagree`, `measured_only`, `unmeasured`, `image_only`. Only `verified` ratings
should be used automatically.

## How it works

```
PDF/photo ─► ingest ──────────────────► Claude (structured output) ─► checks (code) ───────────────► proposal
             page PNGs + numbered        values + line-id citations     does the cited line hold the number?
             text lines with boxes       advice in its own list         do label and value line up, with no other
                                                                          value between them? does the label name
                                                                          this analyte? is the unit printed there,
                                                                          and allowed for it? advice heading above?
```

**The key idea.** The model must cite the text line holding each value **and** the line holding
its label, and code checks both against the PDF's text layer and geometry.
- On the AGRI report, the PDF text lists the values apart from their labels. A model that swapped
  K and Ca would pass a plain "is this number on the page?" check.
- It fails the pairing checks: the label must sit on the value's row or above its column, with no
  other value in between, and must name the same analyte (`Calcio … Ca` cannot label potassium).

## Results (from [results/RESULTS.md](results/RESULTS.md))

**Answer keys**
- **Dev set** (prompt tuned on it): AGRI (22 values, 12 rating bars), Eurofins (87 required + 8
  optional values, 41 bars), and synthetic photos of each report's first page.
- **Held-out:** the Penn State sample (14 + 1 optional values, 3 blank cells, 5 bars) and a photo
  of it.
  - No prompt change was driven by its scores.
  - But its layout was looked at when designing the column-header check, and a few unit tests use
    its geometry.
  - One verifier fix in round 3 (accepting abbreviated labels) was checked against a held-out flag
    (`1pH`) as well as the dev flags that motivated it (AGRI "C.S.C.", "C/N", "Mg / K").
  - So it is not a fully blind test.

**How to read the table**
- P = precision, R = recall (value-level: analyte, number with qualifier, unit, page).
- silent = wrong values stored as `auto_ok`.
- strict = silent error also counting a wrong *pool* or *kind* (measured/derived).
- review = share of values sent to review.
- ratings = bar-chart ratings (DESIGN §3a):
  - coverage = share of answer-key bars that got a rating;
  - accuracy = share of `verified` ratings that match the key;
  - silent = `verified` but wrong.
- One run per cell, final prompt. Photos send every value to review by design, so their silent
  rates are not defined.

| config | dev PDFs: P / R / silent / strict / review | held-out PDF: P / R / silent / strict / review | ratings, dev ; held-out: coverage / accuracy / silent | photos R (dev ; held-out) | $/report (dev PDF) | s/report (dev PDF, mean / max) |
|---|---|---|---|---|---|---|
| vision-opus-5-5-high | 1.00 / 1.00 / 0.00 / 0.01 / 0.01 | 1.00 / 1.00 / 0.00 / 0.29 / 0.07 | 1.00 / 1.00 / 0 ; 1.00 / 1.00 / 0 | 1.00 ; 1.00 | 0.48 | 124 / 205 |
| vision-opus-5-5-low | 1.00 / 1.00 / 0.00 / 0.01 / 0.01 | 1.00 / 1.00 / 0.00 / 0.07 / 0.07 | 1.00 / 1.00 / 0 ; 1.00 / 1.00 / 0 | 0.54 ; 1.00 | 0.33 | 71 / 115 |
| vision-sonnet-5-5-high | 1.00 / 1.00 / 0.00 / 0.01 / 0.01 | 1.00 / 1.00 / 0.00 / 0.29 / 0.07 | 1.00 / 1.00 / 0 ; 1.00 / 1.00 / 0 | 1.00 ; 1.00 | 0.24 | 94 / 156 |
| vision-sonnet-5-5-low | 1.00 / 0.25 / 0.00 / 0.11 / 0.00 | 1.00 / 1.00 / 0.00 / 0.36 / 0.07 | 0.75 / – / 0 ; 1.00 / 1.00 / 0 | 0.40 ; 1.00 | 0.08 | 13 / 19 |
| vision-haiku-5-5-high | 1.00 / 1.00 / 0.00 / 0.04 / 0.01 | 1.00 / 1.00 / 0.00 / 0.29 / 0.07 | 1.00 / 1.00 / 0 ; 1.00 / 1.00 / 0 | 1.00 ; 1.00 | 0.02 | 110 / 167 |
| vision-haiku-5-5-low | 0.99 / 0.99 / 0.00 / 0.18 / 0.02 | 1.00 / 1.00 / 0.00 / 0.36 / 0.07 | 1.00 / 1.00 / 0 ; 1.00 / 1.00 / 0 | 0.98 ; 1.00 | 0.01 | 66 / 103 |
| text-opus-5-5-high (baseline) | 0.99 / 1.00 / 0.00 / 0.01 / 0.03 | 1.00 / 1.00 / 0.00 / 0.07 / 0.07 | 1.00 / 1.00 / 0 ; 1.00 / – / 0 | n/a | 0.36 | 109 / 182 |
| text-sonnet-5-5-high (baseline) | 1.00 / 1.00 / 0.00 / 0.02 / 0.02 | 1.00 / 1.00 / 0.00 / 0.07 / 0.07 | 1.00 / – / 0 ; 1.00 / – / 0 | n/a | 0.18 | 80 / 132 |
| text-haiku-5-5-high (baseline) | 0.99 / 0.99 / 0.00 / 0.05 / 0.03 | 0.80 / 0.79 / 0.00 / 0.00 / 0.73 | 0.90 / – / 0 ; 1.00 / – / 0 | n/a | 0.02 | 104 / 164 |
| text-haiku-5-5-low (baseline) | 0.97 / 0.97 / 0.00 / 0.00 / 0.03 | 1.00 / 0.50 / 0.00 / 0.00 / 0.43 | 0.90 / – / 0 ; – / – / 0 | n/a | 0.01 | 59 / 95 |

### How to read this

**1. No wrong value was stored silently in the final runs.** Across 54 runs (12 configurations × 4
PDFs and 3 photos), every value whose analyte, number or unit was wrong went to review.
- During development, two silent errors occurred:
  - a "%" printed only inside a label;
  - a correct value coded with the wrong analyte (Haiku: "Microbial biomass" as
    `bacterial_biomass`).

  Each led to a generic check, `unit_label_mismatch` and `analyte_label_mismatch`, rather than a
  prompt patch. See ITERATIONS.md.
- A fresh code review earlier built wrong values that slipped past the first checks:
  - a value citing its own line as label;
  - a label from the neighbouring column;
  - a target-range bound;
  - an unlabelled recommendation;
  - a unit the page never prints.

  All of these are caught now, with a test for each.
- Checks reduce risk, they don't remove it. A value can still be wrong in a way the text layer
  cannot reveal.

**2. Rating bars: every `verified` rating is right.**
- Across all configurations there are 0 silent rating errors, and wherever code measured a bar,
  the measurement matched the answer key.
- With page images, the bars on the dev and held-out PDFs get a rating 100 % of the time, except
  for Sonnet at low effort.
- For the default configuration:
  - AGRI gets 9 `verified` and 3 `ambiguous` ratings. Mn, B and OM end within 5 % of a category
    boundary, and the output keeps both neighbouring categories plus the exact position.
  - Eurofins gets 33 `verified` and 8 `ambiguous`.
  - Penn State gets 5 `verified`.
- This matters most for AGRI, which prints no target range: the bar is its only "is this in
  range?" signal.
- Photo ratings come only from the model's reading (`image_only`).
- **`verified` certifies the label, not the normalized level.** Models map labels such as "very
  good" to levels differently. A level mapping that isn't ordered low to high is dropped.
- **The text-only baseline cannot see the bars.** Code still measures them (`measured_only`). Where
  the text model guessed a label from the printed target range and the guess matches the
  measurement, the rating becomes `verified`.
- **Measurement fails safe.** When a chart can't be measured reliably, the rating stays
  `unmeasured` with the model's reading. Tests pin this:
  - eight image sizes (1400–2100 px) on all three layouts;
  - charts with a thick axis line;
  - side-by-side charts;
  - declared scales that skip a category, which are rejected.

**3. Pool and kind are less reliable than the values, and they vary between runs.** "Strict" counts
a value as wrong when its pool or kind (measured vs. derived) differs from the answer key.
- On the held-out report it ranges from 7 % to 36 % of auto-accepted values, and the same
  configuration can land differently on two runs: Opus at high effort scored 7 % in v1.0 and 29 %
  here.
- Its v1.1 misses are one policy question: whether Penn State's Mehlich-3 oxide values (K₂O, MgO,
  CaO) are "exchangeable", as the key says, or "extractable".
- Production should treat pool and kind as reviewable fields until that policy is pinned down.

**4. The checks catch real failures:**
- Sonnet at low effort stops early on the 7-page Eurofins report (5 values). The new
  `uncited_values` warning says so ("43 of 48 bare numbers on page 1 are not cited"), so the
  grower sees an incomplete report rather than a short clean one.
- Text-only Haiku mis-cites Penn State's column headers, so the pairing check sends those values to
  review (73 % review rate).
- In earlier runs, Haiku at high effort once gave no usable citations at all, and all its values
  went to review.

**5. Images vs. text.**
- On these digital PDFs, text-only Opus and Sonnet extract values as well as page images do.
- Only page images can verify rating bars, read photos and scans, or keep Haiku reliable on Penn
  State's layout. That is why the page-image method is the default.

**6. Photos send all values to review (review rate 1.0) by design.** Without a text layer nothing
can be verified. The planned crop re-read (DESIGN §3) would clear matching values; it is not built.
Low-effort configurations also tend to stop early on photos (recall 0.40–0.54).

**7. Small sample.** There are 4 PDFs (one held out) and 3 photos, with one run per configuration.
- RESULTS.md shows bootstrap intervals only where there are at least 2 documents, and they are
  wide.
- One held-out document with 15 values cannot show an error rate below about 20 % with 95 %
  confidence.
- The strict-score swing between runs (point 3) shows that run-to-run variance is real.

**8. Choosing a configuration.**
- **The CLI default stays page images + Opus 5.5 at high effort.** It is the only configuration
  with full recall on every PDF *and* photo, full rating coverage, and no silent errors.
- Opus at low effort matches it on PDFs at 70 % of the cost and 60 % of the time, but stops
  early on photos.
- Haiku at high effort is nearly as complete at about 1/20 of the cost. That makes the cascade
  (Haiku first, Opus only for pages whose checks fail) the next experiment.

**9. Latency misses the 90 s threshold on the 7-page Eurofins report.**
- The default configuration takes 205 s on it, partly because 4 runs ran in parallel.
- The fix is DESIGN §3's page batches processed in parallel. Not built.
- The output token cap is 128k.


## Reports used

| Report | Source | In this repo |
|---|---|---|
| AGRI 2000 Italia, soil analysis, 2022 (Italian, 1 page) | Provided with the task (real orchard report) | `reports/agri-italia/AGRI-2022-A6-redacted.pdf`, **redacted** (names, signature) |
| Eurofins Agro, FertilizationManager sample A6, 2024 (English, 7 pages) | Provided with the task (real orchard report) | `reports/eurofins/Eurofins-2024-A6-redacted.pdf`, **redacted** (client, contacts, signature) |
| Penn State AASL, sample soil test report for tree fruits (English, 2 pages) | [agsci.psu.edu](https://agsci.psu.edu/aasl/soil-testing/fertility/handbooks/tree-fruits/forms/sample-soil-test-report-for-tree-fruits/view) | `reports/penn-state/` (public sample, unchanged) |
| Synthetic phone photos of page 1 of each | `scripts/make_photo_variants.py` (perspective, rotation, shadow, blur, JPEG) | `reports/photos/` |

Redaction is done by `scripts/redact_reports.py`. The text under each redaction is removed from
the PDF text layer, not just covered. The strings it redacts are kept in a gitignored local file.

## Where things are

```
DESIGN.md                    design: research → production
src/soilx/                   ingest.py · prompt.py · llm.py · schema.py · verify.py · vocab.py · numbers.py
                             pipeline.py · cli.py · score.py · matrix.py
eval/gold/*.json             answer keys, hand-transcribed from the PDFs (rules: eval/GOLD_GUIDELINES.md)
eval/datasets.json           which inputs, which answer key, dev/held-out split
results/                     RESULTS.md · ITERATIONS.md · summary.json · outputs/<config>/<doc>.json · cache/
tests/                       offline tests + one live test
docs/superpowers/plans/      the implementation plan the code was built from
```

## Known limitations

- The model-facing schema uses `""` for "absent" because of the API's limit on nullable
  fields. The final output converts these back to nulls.
- Analyte and method vocabularies are checked in code, not in the schema; the schema was too
  large for the API otherwise. Unknown codes become `unmapped` and go to review.
- Values read only from charts (bar lengths, texture triangle) are out of scope by design.
- No backend, UI or monitoring in v1. DESIGN §6 describes them.
