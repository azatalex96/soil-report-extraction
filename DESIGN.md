# Soil lab report extraction: design

Feature for an agronomy platform: a grower uploads a soil lab report (PDF or photo). The system
proposes every measurement as a structured, checked value with a link to the
place in the report it came from. Lab advice is kept apart from measurements.
Reports come from any lab, country, and language.

This document covers the design from research to production (sections 1–6) and
what the first version in this repo builds (section 7).

---

## 1. What the feature does, and what it doesn't

**Input:** one report, 1–20 pages. It can be a digital PDF, a scanned PDF, or
one or more phone photos, in any language.

**Output:** a *proposal*. The platform doesn't store it as fact until the backend has
checked it and, where needed, a person has confirmed it. The proposal contains:

1. **Report metadata:** lab, country, language, the lab's sample ID, the
   grower's sample name, sampling depth, sampling and report dates.
2. **Measurements:** every numeric result printed for the soil sample, each
   with a source link and a review status.
3. **Advice:** fertilizer, lime, and organic-matter recommendations and the
   lab's explanatory messages, kept in their own list.
4. **Issues:** anything the checks found, such as a broken citation, a value
   out of range, or an unknown unit.

**In scope**
- Numbers printed as text: table cells, values in a bar-chart layout, values
  inside narrative text (e.g. "P-supplying capacity is 15").
- The lab's own reference data attached to a value: target range and rating,
  but only where printed as text.
- Values the lab calculated from other values (per-hectare stocks, ratios, %
  saturation), marked as derived.

**Out of scope for now**
- The platform generating its own agronomic advice from the values. That is a
  separate feature that consumes this one's output.
- Converting between extraction methods (e.g. Olsen P → Mehlich-3 P). Those
  conversions are soil-dependent and contested. Values are stored as the lab
  reported them.
- Converting between bases (per hectare ↔ per kg) when that needs bulk
  density or depth the report may not give. Only renames that leave the number
  unchanged are done (ppm → mg/kg, meq/100 g → cmol(+)/kg, ‰ → g/kg,
  mmhos/cm → dS/m). Anything that would change the number, such as mmol+/kg →
  cmol(+)/kg (× 0.1), is kept in its own unit.
- Reading *numbers* from charts: texture triangles, water-retention curves. These
  can't be checked against the text, so they would be unverifiable guesses.
  - Rating bars are the exception, added in v1.1 (§3a). A bar only says which
    category a value falls in, and its length can be measured from the page image,
    so the model's reading can be checked.
- Plant-tissue, water, and manure reports. The extractor classifies the
  document and rejects anything that isn't a soil test.
- **Personal data.** Grower names, addresses, and phone numbers are not
  extracted. The metadata holds only lab and sample identifiers.

**Anti-goals.** The feature fails, even if it "works", if it:
- stores a wrong number without flagging it;
- invents a value for a blank cell;
- files a recommendation (e.g. "K₂O 230 kg/ha") as a measurement;
- depends on per-lab templates, so a new lab silently degrades.

The asymmetry drives the whole design. **A wrong stored value costs more than a
missing one.** A missing value is visible, and the grower types it in. A wrong
value flows into fertilizer decisions.

## 2. Output schema

The schema is versioned (`schema_version`) and defined once as Pydantic models.
The same definition produces the JSON schema sent to the model (structured
output), so the model can only return schema-valid JSON.

```jsonc
{
  "schema_version": "1.0",
  "report": {
    "document_type": "soil_test",            // soil_test | other
    "lab_name": "AGRI 2000 Italia srl", "lab_country": "IT",
    "language": "it",
    "input_kind": "pdf_text",                // pdf_text | pdf_scanned | image
    "decimal_separator": ",",                // declared by the model, checked against the text layer
    "lab_sample_id": "IT30415",
    "client_sample_name": "Plot 7",          // field/plot name as printed (illustrative)
    "sampling_depth_cm": null,               // {from, to}, or null when the report doesn't say
    "sampling_date": "2022-02-10",
    "report_date": null
  },
  "measurements": [{
    "id": "m7",
    "analyte": "K",                          // canonical code, or "unmapped"
    "analyte_label": "Potassio sc. K",       // exactly as printed
    "pool": "exchangeable",                  // total | extractable | exchangeable | plant_available | soil_stock | saturation | ratio | physical | other
    "expressed_as": null,                    // "K2O", "P2O5", "CaCO3" … when the lab reports as an oxide or salt
    "method": {"raw": "Ext Cl.Bario Assorbimento Atomico", "code": "bacl2"},
    "value": {"raw": "440", "number": 440.0, "qualifier": "=", "indicative": false},
    "unit":  {"raw": "ppm", "normalized": "mg/kg"},
    "kind": "measured",                      // measured | derived
    "lab_reference": {"range_raw": null, "low": null, "high": null, "rating_raw": null, "rating": null,
                      "bar": {"label": "M.ALTO", "level": "very_high", "position": 1.0,      // v1.1, §3a
                              "measured_label": "M.ALTO", "neighbour_label": null, "status": "verified"}},
    "source": {
      "page": 1,
      "value_line_ids": ["p1:L41"], "label_line_ids": ["p1:L63"],
      "bbox": [0.28, 0.505, 0.42, 0.518],    // page-normalized x0,y0,x1,y1
      "quote": "440",
      "grounding": "verified"                // verified | image_only | failed
    },
    "review": {"status": "auto_ok", "reasons": []}   // auto_ok | needs_review
  }],
  "advice": [{
    "id": "a2",
    "category": "fertilizer_rate",           // fertilizer_rate | lime | organic_matter | timing | general
    "nutrient": "K2O",
    "amount": {"raw": "230", "number": 230.0, "unit": "kg/ha"},
    "crop": null, "period": "4 years",
    "text": "Potassium (K2O) 230 kg/ha",     // original language; translation is a UI concern
    "source": {"page": 2, "line_ids": ["p2:L30","p2:L31"], "bbox": [...], "grounding": "verified"}
  }],
  "issues": [{"severity": "warning", "code": "texture_sum", "message": "sand+silt+clay = 94 %", "refs": ["m12","m13","m14"]}]
}
```

**Why these fields**

| Field | Why it exists | Example from the three reports |
|---|---|---|
| `value.raw` + `number` | Keep the printed form for audit and parse it separately. Locale decimals are a known source of errors. | `"8,24"` → 8.24 |
| `qualifier` | Censored results are common. Storing `< 140` as 140 is a wrong value. | Eurofins `Zn < 140 g/ha` |
| `indicative` | The lab says the number is not fully reliable. | Eurofins `Si 131210 ind)` |
| `analyte` + `pool` + `method` | The same element is reported very differently across labs, and these must never be compared naively. | K: AGRI 440 ppm BaCl₂-exchangeable. Eurofins 157 mg/kg CaCl₂ plant-available, 225 kg/ha derived. Penn State 0.3 meq/100 g Mehlich-3 |
| `expressed_as` | Labs report as oxides. P₂O₅ is not P (factor 0.436). | Penn State `Phosphate (P₂O₅) 160 lb/A` |
| `kind` | Labs print calculated values next to measured ones. The backend must know which is which, so it doesn't count the same reading twice. | Eurofins p1 per-ha values are "calculated from" p7. Penn State oxide lb/A values come from its Mehlich-3 table |
| `unit.raw` + `normalized` | Normalization only renames units that mean the same thing (factor 1). An unknown raw unit triggers review and is never guessed. | `ppm` → `mg/kg`; `kg N/ha` → `kg/ha` |
| `label_line_ids` | Lets the checks confirm that the value belongs to that label, not just that the number is somewhere on the page (see §3). | AGRI layout |
| `lab_reference` | The lab's interpretation, attached to the value but never mixed into it. Only text-printed ranges and ratings. | Eurofins `1200 - 1800`, rating columns |

**Canonical analyte codes.** A small controlled vocabulary of about 45 codes:
pH (with `method` water/CaCl₂/KCl/buffer), EC, OM, OC, N, NO3_N, P, K,
Ca, Mg, Na, S, Fe, Mn, Zn, Cu, B, Mo, Co, Se, Si, Al, H, CEC, sand, silt,
clay, CaCO3_total, CaCO3_active, CN_ratio, base saturation, bulk density,
biological indicators, and so on. Anything the model can't place gets
`"analyte": "unmapped"` with the printed label kept. A new analyte at a new lab
then shows up in review instead of being forced into the wrong code. The
`unmapped` rate is also a production signal (§6).

## 3. Approach: pipeline, models, methods

```
upload ─► ingest ─────────────────► extract (LLM) ──────► verify (code) ─────► proposal ─► backend checks ─► UI review ─► stored
          • render pages (PNG)      • page images +        • parse numbers
          • text lines + boxes        numbered text lines   • citation check
          • scanned / photo?        • JSON schema output    • label–value alignment
                                                            • unit whitelist, ranges, sums
                                                            • advice-leakage rules
```

1. **Ingest** (PyMuPDF). Each page is rendered to PNG. From digital PDFs, text
   lines are pulled with their bounding boxes and given stable IDs (`p1:L41`).
   If a page has no usable text layer (a scan, or a photo), it goes forward
   with only the image.
2. **Extract.** One Claude call per document. It receives the page images,
   the numbered lines (`p1:L41 [x0,y0,x1,y1] 440`), and an instruction to cite
   the line IDs for each value *and* its label. Structured outputs
   (`output_config.format` with a JSON schema) guarantee valid JSON.
   - Claude's native citations feature can't be used here: it is incompatible
     with structured output, and it returns text spans rather than page boxes.
     So citation is done through line IDs.
   - Long reports are split into page batches, and the report-level metadata
     is passed into each batch.
3. **Verify.** Deterministic code, the same checks the backend runs:
   - **Citation check.** The cited value line must contain `value.raw`, after
     locale normalization. If not, `grounding = failed` and the value goes to
     review.
   - **Label–value alignment.** The label line and the value line must line up
     on the page: either the same row (their vertical ranges overlap) or the
     same column (a header above the value, as in Penn State's lab table).
     This is the check that matters for AGRI. Its text layer lists the 12
     values in a block separate from their labels, so a model that swaps K
     and Ca passes the citation check but fails this one.
   - **Plausibility.** Allowed units per analyte. Hard ranges (pH 0–14, % in
     0–100, texture fractions sum to 100 ± 2). Duplicate analyte+pool+method+unit
     with different values.
   - **Advice leakage.** A measurement whose cited line lies inside a section
     the model marked as advice, or whose label is a fertilizer oxide paired
     with a rate unit (kg/ha, lb/A with a "recommend" context), is flagged.
   - **Image-only values** (photos, scans). These can't be checked against a
     text layer, so a second, cheaper call re-reads a crop of the cited box
     and must return the same number. Any disagreement sends the value to
     review.
4. **Proposal.** Each value is either `auto_ok` or `needs_review` with the
   reasons. The UI shows `needs_review` values first, with the source box
   highlighted on the page image.

**Methods compared**

| Method | What the model sees | Expected weakness | Status |
|---|---|---|---|
| M1 text-only | PDF text dump | Loses layout (AGRI). No photos | Baseline, measured |
| **M2 images + numbered lines** | Page PNGs and line IDs with boxes | Costs more per page | **Chosen, measured** |
| M3 native PDF input + citations | PDF document block | Citations can't be combined with structured output. No boxes | Rejected on API constraints |
| M4 OCR/layout tokens → LLM picks token IDs | Words with positions only | Needs an OCR stack for photos. Can't see table structure drawn as graphics | Considered. Good later as a cheaper path for known high-volume labs |
| Per-lab templates / rules | — | Breaks on every new lab, against the goal | Rejected |
| Fine-tuned document model (Donut/LayoutLMv3) | — | No labelled training data yet | Revisit once production labels exist (§6) |

**Models compared:** `claude-opus-5-5`, `claude-sonnet-5-5`,
`claude-haiku-5-5`, at two effort levels each (low, high). Thinking is
adaptive on all of them. Server-side refusal fallback is enabled; a refusal is
unlikely on this content, but a silent failure would be worse.

**How the model is chosen:** first filter to configurations that meet the
release thresholds in §5 on the held-out set. Among those, pick the lowest
cost per report, then the lowest latency. If no single cheap model passes, the
next design to measure is a cascade: Sonnet extracts, and Opus re-extracts
only pages with failed checks. That is cheaper than running Opus everywhere,
but it is only worth building if measured.

## 3a. Rating bars (v1.1)

Many labs show their rating of a value only as a bar against a category scale:
AGRI "M.BAS. … M.ALTO", Penn State "Deficient / Optimum / Exceeds", Eurofins
"low … high". For labs that print no target range (AGRI), the bar is the only
"is this in range?" signal. The model reads the bars, and code measures them.

1. **The model declares each scale.** It gives the page, the header line ids,
   the header labels in low → high order, and each label's normalized level
   (`very_low … very_high`, or "" if a label doesn't map, e.g. "very good").
   For each value, it gives the label its bar reaches (`bar_label`), read from
   the image.
2. **Code measures.**
   - Bars are found by pixel analysis of the page image we already render (dark
     horizontal runs), so raster charts (AGRI) and vector charts (Eurofins,
     Penn State) take the same path.
   - A bar belongs to a value when it fills at least 30 % of the value's
     text-line height in that row, starts at the chart's start, and the value's
     citation was verified. The chart is the nearest one whose header is above the
     value and which starts to its right, so side-by-side charts are told apart.
   - Columns that are also dark just above and below the row (gridlines, axis
     lines) never count as bar by themselves.
   - Header label positions come from the header line's words.
   - Category boundaries come from the chart's own vertical gridlines when it
     draws them. Otherwise they sit halfway between adjacent header labels.
   - The bar's end gives `position` (0 = scale start, 1 = scale end) and the
     measured category.
   - A declared scale is rejected when it skips a header word or when the chart
     draws more columns than it declares labels.
   - A level mapping not ordered low → high is dropped: `verified` certifies the
     label, not the level.
3. **They are compared.** `status` is:
   - `verified`: measured = read, and the end is more than 5 % of the scale away
     from a boundary.
   - `ambiguous`: the end lies within 5 % of a boundary. Both neighbours are
     reported, because the chart itself doesn't settle it: AGRI's Mn and B bars
     sit at 0.40, between BASSO and NORMALE.
   - `disagree`: measured ≠ read.
   - `measured_only`: code measured a bar the model did not read.
   - `unmeasured`: no scale or bar was found, so only the model's reading is kept.
     A chart covers only the rows its bars span, so a table elsewhere on the page
     is never measured against it.
   - `image_only`: photos and scans, which have no header lines to anchor a scale.
4. **A rating never changes the value's own review status.** It is the lab's
   interpretation, so it gets its own status, and the backend should use only
   `verified` ratings automatically.

Scoring:
- **Rating coverage:** answer-key bars that got any rating.
- **Rating accuracy:** among `verified` ratings, the share matching the answer key.
- **Silent rating errors:** `verified` but wrong, including a `verified` bar on a
  value whose answer key has no bar.

The answer key records the bar category read by eye from zoomed renders, with two
acceptable labels where a bar sits on a boundary. For Eurofins, the printed target
range gives a second, independent check (inside the range should read "good").
The AGRI bar ends had been measured during the feasibility check before
annotation, so the AGRI keys are not fully independent of the code. The author
confirmed all 12 against an annotated render of the chart (2026-11-29).

## 4. Building the test set

**What to cover.** The test set is planned as a coverage matrix, not a pile of
PDFs:

| Dimension | Values to cover |
|---|---|
| Lab / country / language | IT, NL/EN, US/EN to start. Then the labs the platform's growers actually use (Armenia, EU, US), aiming at ≥ 3 languages |
| Units system | ppm, meq/100 g, mmol+/kg, kg/ha, lb/A, oxide forms |
| Layout | single table, bar chart with values, multi-page with appendix, two-column narrative |
| Input kind | digital PDF, scanned PDF, phone photo (skewed, shadowed, partial) |
| Traps | censored `<`, indicative flags, blank cells, same analyte in two units, measured vs derived, advice containing numbers |

**Sources.** Real orchard reports from the platform's growers, with consent and
names redacted. Public sample reports from labs and extension services.
Photo variants of the digital reports: real phone photos of printouts, plus
synthetic ones (perspective warp, blur, JPEG noise, shadow).

**With product and domain experts**
1. **Product** writes a one-page annotation guideline with examples from real
   reports. It defines what counts as a measurement, derived vs measured, what
   counts as advice, and what to do with chart-only data. This is where scope
   decisions get made, once.
2. **A soil scientist or agronomist** labels analyte code, pool, method, and
   kind. Values and units are transcribed from the source, never pre-filled
   from model output (pre-filling anchors the annotator to the model's
   mistakes).
3. **Two annotators label 20 % of the reports.** Agreement is measured: exact
   match on values, Cohen's κ on pool/kind. Disagreements are settled by the
   expert and become new guideline examples.
4. **Split by lab, not by page.** The held-out set contains labs the prompt
   was never tuned on. That mirrors how this feature will be evaluated,
   and how production will look when a new lab appears.

## 5. Metrics, baseline, release thresholds

**Unit of scoring:** one measurement fact = (analyte, pool, method code, kind,
value with qualifier, normalized unit, page). Predictions are matched to the
answer key one-to-one on those keys.

| Metric | Definition | Why |
|---|---|---|
| **Silent error rate** (headline) | Wrong values marked `auto_ok` ÷ values marked `auto_ok` | What actually reaches fertilizer decisions without a human looking |
| Value precision | Correct ÷ extracted | Raw model accuracy before the checks |
| Value recall | Correct ÷ in answer key | Missing values cost the grower typing time |
| Review rate | `needs_review` ÷ extracted | The cost of safety. If everything is flagged, the feature is useless |
| Catch rate | Wrong values flagged ÷ wrong values | Whether the checks earn their keep |
| Hallucinated values | Extracted values with no counterpart in the answer key, including filled blank cells | Directly tests anti-goal 2 |
| Advice leakage | Advice items found in measurements (and the reverse) | Directly tests anti-goal 3 |
| Provenance accuracy | Correct page, and the box contains the value | The "link to where it came from" requirement |
| Field accuracy | method / pool / kind / lab_reference on matched values | Secondary fields the backend logic uses |
| Cost, latency | $ per report, p50/p95 seconds | Choosing between models |

**Baseline:** M1 text-only with Sonnet. It is the simplest thing that could
work, and every other configuration has to beat it.

**Release thresholds** (proposed, to be agreed with product). They are set from
the cost of each error, then checked against what is measurable:
- silent error rate ≤ 0.5 %
- recall ≥ 95 % on digital PDFs, ≥ 85 % on photos
- 0 hallucinated values and 0 advice leakage on the test set
- provenance ≥ 98 %
- review rate ≤ 15 %
- p95 latency ≤ 90 s; cost ≤ $0.50 per report

Values within a report are correlated, so confidence intervals are computed by
bootstrapping over **reports**, not values. A threshold counts as met only if
the lower bound clears it. With a handful of reports the intervals are wide,
and the results say so instead of claiming a precision the data can't support.

## 6. Production: integration, regressions, monitoring, feedback

**Backend integration**
- **Async job flow:** `POST /soil-reports` (file) → job ID. A worker runs the
  pipeline. The result JSON is stored as a proposal.
- **The backend re-runs the deterministic checks itself.** The checks are a
  shared library, and the backend's copy is authoritative. Then it adds
  context-aware checks, such as a big jump from the same field's previous
  report.
- **On confirm,** a measurement is stored with provenance: file hash, page,
  box, extraction run ID, model ID, prompt and schema version.
- Re-uploading the same file (same hash) returns the existing result. The
  original file, page renders, and the raw model response are kept for audit.

**Catching regressions**
- **Unit tests** for the deterministic parts: number parsing, unit mapping,
  alignment geometry.
- **The eval suite runs on every change** to the prompt, model ID, schema, or
  verifier. It compares per report against the last release and blocks a merge
  if any threshold metric regresses beyond its confidence interval. It is
  cost-capped and runs on pinned model IDs.
- **Model upgrades run in shadow first:** the new model processes a sample of
  recent real uploads alongside the current one, and the differences are
  reviewed before switching.

**Monitoring** (per run, aggregated by lab and language):
- schema-valid rate, refusals, fallbacks
- check-failure rate by check
- review rate
- **grower edit rate per field.** This is the best proxy for real errors.
- `unmapped` analyte rate and unknown-unit rate. A spike means a new lab or
  format.
- cost and latency

Alerts fire on shifts, not absolute values.

**Feeding failures back**
1. A grower edit, a check failure, or a rejected upload creates a triage item
   with the report attached.
2. Weekly, an expert labels a sample of triaged reports, weighted toward new
   labs and toward edits that changed a value that had been `auto_ok` (silent
   errors that got caught).
3. The labelled reports join the test set in the right matrix cell, some as
   held-out.
4. Recurring patterns become guideline examples or new checks, rather than
   prompt patches for one lab.

## 7. What this repo builds (v1)

- **Python 3.12 command-line tool:**
  - `soilx extract <file> [--model --method]` writes a proposal JSON.
  - `soilx eval` runs the comparison matrix and writes `RESULTS.md`.
- **Pipeline:** ingest (PyMuPDF) → extract (Anthropic SDK, structured
  output) → verify (citation, alignment, units, ranges, leakage).
- **Methods M1 and M2 × models Opus / Sonnet / Haiku,** on the three reports
  plus photo variants.
- **Answer key:** `eval/gold/*.json`, transcribed by hand from the source
  PDFs independently of the extractor, then spot-checked by the author against the
  PDFs (`eval/GOLD_GUIDELINES.md`). Split: AGRI and
  Eurofins are the dev set used for prompt tuning. Penn State is held out:
  the prompt is not tuned on it.
- **Not in v1:** backend, UI, monitoring, the crop re-read check for photos
  (designed in §3, built only if time allows), `derived_from` links between
  derived and measured values.

### Decisions made by the author (open to correction)
- Lab ratings and target ranges are attached to measurements, not treated as
  advice. Recommendations and messages are advice.
- Numbers inside the lab's explanatory text (e.g. "P-supplying capacity is
  15", field capacity 37.1 %) count as measurements, `kind = derived`.
- Ratings shown only as bars: read by the model, measured by code, and only `verified` ones are trusted (v1.1, §3a).
- Personal data is not extracted.
- Penn State is the held-out report.

## 8. Measured results (v1)

The full tables are in [results/RESULTS.md](results/RESULTS.md); the reading guide is in the
README; the iteration log is in [results/ITERATIONS.md](results/ITERATIONS.md). In short:

- **No value with a wrong analyte, number or unit was stored silently in the final runs.** That
  covers 54 runs: 12 configurations on 4 PDFs and 3 photos, with Penn State held out from tuning.
  - The one silent error seen during development (a "%" unit printed only in a label) led to a
    generic check (`unit_label_mismatch`). It was not fixed by a prompt patch.
  - A fresh code review then built adversarial outputs that the first checks let through:
    self-cited labels, labels from a neighbouring column, target-range bounds, unlabelled
    recommendations, and units never printed. Each now has a check and a test (§3).
- **Pool and kind are weaker than values.** Counting a wrong pool or kind as an error, the cheap
  configurations disagree with the answer key on 29–36 % of auto-accepted held-out values;
  Opus and Sonnet at high effort on 7 % (1 value). Part of this is annotation policy, part is
  real error (e.g. lab-calculated oxide values labelled "measured").
  - Production should treat pool and kind as reviewable fields, or move to a model and effort
    that gets them right, before the backend relies on them.
- **Accuracy (value-level).** With page images, all three models reach precision and recall of
  0.99–1.00 on the dev PDFs and 1.00 on the held-out PDF.
- **Thresholds not met in v1:**
  - Latency on the 7-page report (85–199 s against a 90 s target). The fix is parallel page
    batches, §3.
  - Review rate on photos (1.0). The fix is the crop re-read check, §3.
- **Model choice is not settled by this data.** There is 1 held-out document (15 values) and one
  run per configuration.
  - The CLI default is page images + Opus 5.5, high effort, which has the lowest strict error.
  - The cheapest configuration passing value-level thresholds on held-out is Haiku 5.5 at low
    effort. That makes the Haiku → Opus cascade in §3 the next thing to measure, with repeated
    runs on a larger test set.

### v1.1: rating bars (§3a)

The answer key has 58 bars: AGRI 12, Eurofins 41, Penn State 5. Five of them sit on a
boundary and accept two labels.

- **Every `verified` rating is correct, in all 12 configurations**, with 0 silent rating
  errors. Wherever code measured a bar, the measurement matched the answer key.
- **Coverage.** Page-image configurations rate 100 % of the answer-key bars on the dev and
  held-out PDFs. The exception is Sonnet at low effort, which also stops extracting values early.
- **Statuses for the default configuration:**
  - AGRI: 9 `verified`, 3 `ambiguous` (Mn, B, OM sit within 5 % of a boundary).
  - Eurofins: 33 `verified`, 8 `ambiguous`.
  - Penn State: 5 `verified`.
  - Photos: `image_only`.
- **Checks added while tuning on the dev set:**
  - `measured_only`, when the model didn't read a bar that code measured.
  - `uncited_values`, a page warning that catches early-stopping runs. It fires only on those
    runs in the final results.
  - `analyte_label_mismatch`, which caught Haiku coding "Microbial biomass" as
    `bacterial_biomass`.
