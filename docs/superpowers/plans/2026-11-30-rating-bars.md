# Rating Bars (v1.1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extract each value's rating from the lab's bar chart, where the model reads it and code measures it from the page image, and report a status saying how far it can be trusted.

**Architecture:**
- The model declares each rating scale (header line ids, labels low → high, normalized levels) and reads `bar_label` per value.
- `bars.py` finds the header label positions (from words), the category boundaries (vector gridlines, else pixel-detected gridlines, else midpoints) and the bar end (dark pixel run in the value's row of the page PNG).
- `verify.py` compares reading and measurement into `lab_reference.bar`.
- Scoring gains rating metrics against answer-key bar labels.

**Tech Stack:** as v1 (Python 3.12, pymupdf, numpy, Pillow, pydantic, anthropic).

**Spec:** `DESIGN.md` §3a (and §2 `lab_reference.bar`).

## Global Constraints

- No git operations; checkpoints instead of commits (unchanged from v1).
- A rating never changes the value's own `review` status (DESIGN §3a.4).
- Status values exactly: `verified`, `ambiguous`, `disagree`, `unmeasured`, `image_only`.
- Ambiguity margin: bar end within **5 %** of the scale span from a boundary → `ambiguous`.
- The model-facing schema stays free of nullable fields and large enums (API limits: ≤ 16 union params). Absent = `""` / `[]`.
- The prompt names no lab.
- Measurement uses only `Document` data (page PNG, lines, words, vlines). No PyMuPDF calls outside `ingest.py` (thread safety).
- The answer-key bar labels are read by eye from zoomed renders, not from `bars.py` output. AGRI bar ends were seen during recon, so this is disclosed in GOLD_GUIDELINES, and the user is asked to confirm the AGRI bar keys.

## Review Focus

1. **A tiny bar hidden by the origin gridline** (Eurofins Zn/Mn "< 140"). It must never become a wrong `verified` rating: either the lowest category or `unmeasured`. Test in Task 3.
2. **A header label that wraps onto two lines** (Eurofins p2 "very / good"). Its position must be the union of both words. Test in Task 3.
3. **A scale declared in the wrong order.** It must produce `disagree`, never `verified`. Test in Task 4.
4. **A model that claims a bar where the row has none.** It must produce `unmeasured`, never `verified`. Test in Task 4.
5. **Photos** must always produce `image_only`. Test in Task 4.

---

### Task 1: Ingest words and vector vertical lines

**Files:** Modify `src/soilx/ingest.py`. Test: `tests/test_ingest.py`.

**Interfaces — Produces:**
- `Line.words: tuple[tuple[str, tuple[float,float,float,float]], ...]` (normalized bbox), default `()`.
- `Page.vlines: list[tuple[float, float, float]]` (normalized x, y0, y1) for vector vertical lines (`l` items with |dx| < 0.5 pt and length > 15 pt, and `re` items narrower than 1.5 pt and taller than 15 pt), default `[]`.

- [ ] **Step 1: Write failing tests.**
  - `test_line_words_agri_header`: the line containing "M.BAS." has 5 words, `M.BAS.` … `M.ALTO`, with increasing x.
  - `test_vlines_eurofins_p1`: page 1 has vlines with x·width ≈ 432, 462, 492, 522, 552 (± 1 pt).
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Use `page.get_text("words")`; assign each word to the line whose bbox contains the word's centre. Use `page.get_drawings()` for the vlines.
- [ ] **Step 4: Run them.** Expected: PASS. Then run the full suite. Expected: green.

### Task 2: Schemas

**Files:** Modify `src/soilx/schema.py`. Test: `tests/test_schema.py`.

**Interfaces — Produces:**
- `LLMRatingScale(page: int, header_line_ids: list[str], labels: list[str], levels: list[RatingOrEmpty])`.
- `LLMOutput.rating_scales: list[LLMRatingScale]`.
- `LLMMeasurement.bar_label: str` (the header label as printed, or "").
- `BarRating(label: str|None, level: str|None, position: float|None, measured_label: str|None, neighbour_label: str|None, status: Literal[...5 statuses])`.
- `LabReference.bar: BarRating | None = None`.

- [ ] **Step 1: Write failing tests.**
  - `test_rating_scale_schema_strict`: the existing no-union / all-required walk still passes, and `rating_scales` is present.
  - `test_bar_label_defaults_empty`: `bar_label=None` → `""`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Update `make_out` / `make_m` in conftest with the new fields' defaults.
- [ ] **Step 4: Run the full suite.** Expected: green.

### Task 3: `bars.py`, measuring a bar against a scale

**Files:** Create `src/soilx/bars.py`, `tests/test_bars.py`.

**Interfaces:**
- Consumes: `Document`, `Page`, `Line` (Task 1).
- Produces:
  - `ScaleGeometry(page, labels: list[str], centers: list[float], boundaries: list[float], origin: float, end: float)`, in normalized page x.
  - `scale_geometry(doc, page: int, header_line_ids: list[str], labels: list[str]) -> ScaleGeometry | None`. Returns None if any label can't be located.
  - `measure_bar(doc, geom: ScaleGeometry, row: Line) -> BarMeasure | None`, where `BarMeasure(end: float, position: float, label: str, neighbour: str | None)`.

Algorithm decisions:
- **Label location.** Collect the words of the cited header lines in reading order (y, then x). Match each label's tokens sequentially (case- and punctuation-insensitive). A label's position is the union bbox of its matched words, and its centre is the midpoint.
- **Boundaries.** For each pair of adjacent centres, take a gridline strictly between them: a vector vline first, else a pixel gridline, i.e. a PNG column dark (< 170) in ≥ 60 % of the chart rows, collapsed to its centre. Pick the one closest to the midpoint. If there is none, use the midpoint.
- **Bar run.** In the row band (the value line's y-range), within x ∈ [first label x0 − 0.08, last label x1 + 0.03], the bar run is the longest run of columns whose dark fraction (luminance < 140) is ≥ 0.4.
  - Pixel columns within ±1 px of a gridline count as dark only if their neighbours are dark too.
  - Runs shorter than 2 px → None.
- **Origin and end.** `origin` = the median start of bar runs over all rows on the page that have one. `end` = max(last label x1, last gridline, max bar end).
- **Classification.** `position = (bar_end − origin) / (end − origin)`, clipped to 0–1. `label` = the band containing bar_end. `neighbour` = the adjacent band's label if |bar_end − nearest boundary| < 0.05·(end − origin), else None.

- [ ] **Step 1: Write failing tests** with the real redacted PDFs:
  - `test_agri_scale_labels_and_bands`: 5 labels, boundaries from midpoints (no gridlines).
  - `test_agri_k_is_m_alto`: K row → label `M.ALTO`, position > 0.95.
  - `test_agri_om_is_m_bas`: OM → `M.BAS.`.
  - `test_agri_mn_is_ambiguous`: Mn row → neighbour is not None, and {label, neighbour} = {BASSO, NORMALE}.
  - `test_eurofins_boundaries_from_vector_lines`: boundaries ≈ 462/492/522/552 pt (± 1 pt).
  - `test_eurofins_total_n_stock_is_good`: the value 1320 (range 1200–1800) → `good`.
  - `test_eurofins_tiny_bar_not_misread` (Review Focus 1): Zn "< 140" row → None or label `low`.
  - `test_eurofins_p2_very_good_label_located` (Review Focus 2): the label "very good" centre lies between 526 and 543 pt.
  - `test_penn_bands_from_pixel_gridlines`: boundaries ≈ 290/370 pt.
  - `test_penn_p2o5_deficient_mgo_optimum`: 160 → Deficient, 332 → Optimum, pH 7.0 → `Exceeds Crop Needs`.
  - `test_row_without_bar_returns_none`: Eurofins "Organic matter" p1 row → None.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** Expected: PASS. Then the full suite.

### Task 4: Integrate into `verify`

**Files:** Modify `src/soilx/verify.py`. Test: `tests/test_verify_bars.py`.

**Interfaces — Consumes:** `scale_geometry`, `measure_bar` (Task 3); `LLMOutput.rating_scales`, `bar_label`, `BarRating` (Task 2).

Status rules:
- Image-only page → `image_only`, label/level from the model's reading.
- No scale for the page, or the scale fails to locate, or no bar is measured:
  - if the model gave a `bar_label` → `unmeasured`;
  - otherwise no `bar`.
- Measured with a neighbour:
  - `ambiguous`;
  - label = the model's reading if it is one of {label, neighbour}, else the measured label.
- Measured with no neighbour:
  - `verified` if the model's reading equals the measured label (normalized compare);
  - otherwise `disagree`, keeping both.
- `level` comes from the scale's `levels` at the final label's index ("" → None).
- Values outside any chart row get no bar unless the model gave a `bar_label` (→ `unmeasured`).

- [ ] **Step 1: Write failing tests:**
  - `test_bar_verified_agri_k`
  - `test_bar_ambiguous_agri_mn`
  - `test_bar_disagree_when_reading_differs`
  - `test_reversed_scale_is_not_verified` (Review Focus 3)
  - `test_claimed_bar_on_row_without_bar_is_unmeasured` (Review Focus 4)
  - `test_photo_bar_is_image_only` (Review Focus 5)
  - `test_bar_never_changes_value_review_status`
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Compute one `ScaleGeometry` per declared scale (cache by page); the rows are each measurement's value line.
- [ ] **Step 4: Run the full suite.** Expected: green.

### Task 5: Prompt

**Files:** Modify `src/soilx/prompt.py`. Test: `tests/test_llm.py`.

- [ ] **Step 1: Write failing test.** `test_prompt_explains_rating_scales`: SYSTEM_PROMPT mentions `rating_scales`, `bar_label`, and "low to high".
- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Add a RATING BARS section** (generic, no lab names):
  - Declare one scale per chart: page, header line ids, labels exactly as printed in low → high order, and each label's normalized level ("" if it doesn't map).
  - For each value with a bar, `bar_label` = the header label whose column the bar's end reaches. Read it from the image.
  - Leave `bar_label` "" if the value has no bar.
  - Keep `rating_raw` for printed rating words only.
- [ ] **Step 4: Run the suite.** Expected: green.

### Task 6: Answer keys for bars

**Files:** Modify `eval/gold/*.json`, `eval/GOLD_GUIDELINES.md`, `tests/test_gold.py`.

- **Gold format:**
  - Top level: `"scales": [{"page": p, "labels": [...]}]`.
  - Per measurement: optional `"bar": [label, ...]`, the acceptable labels (two when a bar sits on a boundary by eye).
- [ ] **Step 1: Write failing test.** `test_bar_labels_belong_to_page_scale`: every gold `bar` label is in that page's scale labels, and each of the 3 files has ≥ 1 scale.
- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Annotate by eye** from 3× zoomed crops of each chart (rendered to the scratchpad):
  - AGRI: 12 bars. Penn State: 5. Eurofins: page-1 and page-2 rows that have bars.
  - Cross-check Eurofins: inside the printed range ⇔ `good`, below → low side, above → high side.
  - Disclose the AGRI recon contamination in GOLD_GUIDELINES.
- [ ] **Step 4: Run the gold tests.** Expected: PASS.

### Task 7: Scoring and report

**Files:** Modify `src/soilx/score.py`, `src/soilx/matrix.py`. Test: `tests/test_score.py`.

**Interfaces — Produces:**
- `DocScore` gains `bar_gold, bar_rated, bar_verified, bar_verified_correct, bar_ambiguous, bar_ambiguous_ok`, counted over *correct* value pairs whose gold has `bar`.
- Metrics:
  - `rating_coverage` = rated / gold
  - `rating_accuracy` = verified_correct / verified
  - `rating_silent_errors` = verified − verified_correct (a count)
- RESULTS.md columns `rating cov`, `rating acc (verified)`, `rating silent`.

- [ ] **Step 1: Write failing tests:**
  - `test_rating_verified_correct`
  - `test_rating_verified_wrong_counts_silent`
  - `test_rating_ambiguous_counted_ok_when_gold_in_pair`
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Compare labels case- and punctuation-insensitively.
- [ ] **Step 4: Run the full suite.** Expected: green.

### Task 8: Run, iterate on dev, document

- [ ] **Step 1: Run** `soilx eval --dry-run`, then `soilx eval` (the new prompt changes the fingerprint, so everything re-runs).
- [ ] **Step 2: Iterate.** On the dev rating errors, at most 2 rounds, changes generic only. Log them in ITERATIONS.md, round 4.
- [ ] **Step 3: Update the docs:**
  - README: results table rating columns, a "how to read" bullet, and an example `bar` object.
  - DESIGN §8: measured rating results.
  - AI_TOOLS: the v1.1 step.
- [ ] **Step 4: Checkpoint.** `pytest -q` green, plus `pytest -m live` green.

### Task 9: Final review

- [ ] **Step 1: Review.** A fresh reviewer (Opus sub-agent, read-only) reviews the v1.1 changes against DESIGN §3a and this plan's Review Focus.
- [ ] **Step 2: Fix pass.** Fix each Critical and Important finding with a failing test first. Minor findings are deferred to the ledger.
