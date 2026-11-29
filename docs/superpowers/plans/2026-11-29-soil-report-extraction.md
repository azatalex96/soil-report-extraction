# Soil Report Extraction v1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Python CLI that turns a soil lab report (PDF or photo) into a checked proposal JSON (measurements with source links, advice kept separate), plus an evaluation harness that scores model/method configurations against hand-made answer keys.

**Architecture:** ingest (PyMuPDF: page PNGs + numbered text lines with boxes) → one structured-output Claude call per document → deterministic verifier (citation, label–value alignment, units, ranges, leakage) → `Proposal`. A scorer matches proposals to gold answer keys; a matrix runner compares methods × models × effort and writes `results/RESULTS.md`.

**Tech Stack:** Python 3.12, `anthropic` ≥ 0.112 (beta messages stream), `pymupdf`, `pydantic` v2, `python-dotenv`, `opencv-python` + `numpy` (photo variants), `pytest`.

**Spec:** `DESIGN.md` (approved 2026-11-29). Sections referenced as §N.

## Global Constraints

- **No git operations.** No `git init`/`add`/`commit`/`push`, no `gh`. The user handles version control. "Checkpoint" steps replace commits: run the full test suite and report.
- Python 3.12 in a project venv `.venv`. Install with `pip install -e ".[dev]"`. Console entry point `soilx = "soilx.cli:main"`.
- Models: `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`. Effort levels `low` and `high` via `output_config={"effort": ...}`. Omit `thinking` (adaptive by default). Always stream (`client.beta.messages.stream(...).get_final_message()`), `max_tokens=64000`.
- Refusal fallback: on Opus and Sonnet only, pass `betas=["server-side-fallback-2026-07-01"]` and `fallbacks="default"`. Haiku 5.5 has no server-side fallback, so omit both there.
- Structured output via `output_config={"format": {"type": "json_schema", "schema": <strict schema>}}`. Native citations are not used (incompatible).
- The API key is loaded from `.env` with `python-dotenv` (the value is quoted). Never print, log, or write the key.
- All text I/O is UTF-8. JSON is written with `ensure_ascii=False, indent=2`. `cli.main` calls `sys.stdout.reconfigure(encoding="utf-8")` (the Windows console is cp1252).
- Page images are PNG with the long edge = 1568 px (`IMAGE_LONG_EDGE_PX`).
- Line IDs: `p{page}:L{n}`. Page is 1-based. `n` is 1-based per page, counting non-empty `get_text("dict")` lines in PyMuPDF order. Boxes are page-normalized `[x0, y0, x1, y1]` in 0–1.
- Unit normalization is factor-1 synonyms only (DESIGN §1). Never rescale a number.
- No personal data in outputs: no grower or person names, addresses, phones, or client numbers. The repo contains only **redacted** copies of the two orchard PDFs. The originals at the project root are gitignored.
- **Held-out split:** `pennstate-sample` and `pennstate-sample-photo`. No prompt or verifier change may be motivated by their scores (Task 10).
- The runner caches raw responses and never re-calls the API for a cached `(config, doc)` unless `--force`.

## Review Focus

1. **Decimal-separator ambiguity.** `"1,320"` is 1320 in a US report and 1.32 in an Italian one. The parser must use the report-level `decimal_separator` the model returns, never guess per value. Test owned by Task 1.
2. **Truncated or refused model output.** `stop_reason` of `max_tokens` or `refusal` must raise `ExtractionError` with the reason, never partially parse JSON. Test owned by Task 7.
3. **Citations to line IDs that don't exist, or that sit on another page.** The value gets `grounding="failed"` and `needs_review`. No crash. Test owned by Task 6.
4. **Scanned PDF with no text layer.** Pages are ingested as images (`input_kind="pdf_scanned"`, no lines). Values come out `image_only` and go to review. Test owned by Task 4.
5. **Non-ASCII output on a Windows console** (`µ`, `‰`, `₂`). The CLI must not crash and must write UTF-8 JSON. Test owned by Task 7.

---

## File Structure

```
pyproject.toml                    deps, entry point, pytest config (marker: live)
.gitignore                        + /*.pdf, /*.PDF (originals), results/cache/
src/soilx/
  vocab.py        analyte codes, pools, method codes, ratings, unit synonym table, plausibility ranges
  numbers.py      parse_value / parse_range: raw printed strings → numbers + qualifier/flags
  ingest.py       load_document(paths) → Document (pages, PNGs, numbered lines)
  schema.py       Pydantic: LLMOutput (model-facing) and Proposal (final, DESIGN §2); strict_json_schema()
  verify.py       verify(doc, llm_out) → Proposal  (all deterministic checks)
  prompt.py       SYSTEM_PROMPT, build_user_content(doc, method)
  llm.py          call_extractor(...) → (LLMOutput, RunMeta); ExtractionError
  pipeline.py     extract(paths, model, effort, method) → Proposal
  score.py        match + metrics per document; aggregate + bootstrap CI
  matrix.py       configs × datasets runner with cache; writes results/
  cli.py          `soilx extract`, `soilx eval`
scripts/
  redact_reports.py      originals → reports/<lab>/…-redacted.pdf
  make_photo_variants.py rendered page → synthetic phone photo JPGs
reports/                  redacted PDFs, penn-state PDF, photos/
eval/datasets.json        registry: doc id, input paths, gold file, split, pages
eval/gold/*.json          hand-made answer keys
results/                  outputs/<config>/<doc>.json, summary.json, RESULTS.md
tests/                    one test module per src module
README.md, AI_TOOLS.md
```

---

### Task 1: Project scaffold, vocabulary, number parsing

**Files:**
- Create: `pyproject.toml`, `src/soilx/__init__.py`, `src/soilx/vocab.py`, `src/soilx/numbers.py`, `tests/test_numbers.py`, `tests/test_vocab.py`
- Modify: `.gitignore` (add `/*.pdf`, `/*.PDF`, `results/cache/`, `*.egg-info/`)

**Interfaces:**
- Produces (`vocab.py`):
  - `ANALYTES: frozenset[str]`, which must include `pH, EC, OM, OC, C_inorganic, N_total, NO3_N, P, K, Ca, Mg, Na, S, Fe, Mn, Zn, Cu, B, Mo, Co, Se, Si, Al, H, CEC, base_saturation, acidity_exch, sand, silt, clay, fraction_lt16um, CaCO3_total, CaCO3_active, CN_ratio, CS_ratio, Mg_K_ratio, SOC_SOM_ratio, bulk_density, plant_available_water, field_capacity, irrigation_point, wilting_point, crumbling_score, slaking_score, wind_erosion_risk, OM_breakdown_rate, microbial_biomass, microbial_activity, fungal_biomass, bacterial_biomass, fungal_bacterial_ratio, unmapped`
  - `POOLS = ("total","extractable","exchangeable","plant_available","soil_stock","supplying_capacity","saturation","ratio","physical","biological","other")`
  - `METHOD_CODES` including `water_1_2, water_1_1, cacl2, kcl, mehlich3, mehlich_buffer, olsen, bacl2, dtpa_lindsay_norvell, azomethine_h, kjeldahl, walkley_black, bouyoucos, calcimeter, druineau, nirs, sum_of_cations, other`
  - `RATINGS = ("very_low","low","optimum","high","very_high")`
  - `normalize_unit(raw: str | None) -> str | None` (None = unknown)
  - `PLAUSIBLE: dict[tuple[str, str], tuple[float, float]]`, keyed by `(analyte, normalized_unit)`
- Produces (`numbers.py`):
  - `ParsedValue(number: float | None, qualifier: Literal["=","<",">","<=",">="], indicative: bool, ok: bool)`
  - `parse_value(raw: str, decimal_separator: Literal[",", "."]) -> ParsedValue`
  - `parse_range(raw: str | None, decimal_separator) -> tuple[float | None, float | None]`

- [ ] **Step 1: Create the venv and project.** Run `python -m venv .venv`, write `pyproject.toml` (setuptools, `src` layout, deps from the Tech Stack, `[project.optional-dependencies] dev = ["pytest"]`, `[tool.pytest.ini_options] markers = ["live: calls the Anthropic API"]`, `addopts = "-m 'not live'"`), then `.venv/Scripts/pip install -e ".[dev]"`. Expected: install succeeds; `.venv/Scripts/python -c "import soilx"` exits 0.

- [ ] **Step 2: Write failing tests**

```python
# tests/test_numbers.py
from soilx.numbers import parse_value, parse_range
def test_comma_decimal():        assert parse_value("8,24", ",").number == 8.24
def test_dot_decimal():          assert parse_value("7.0", ".").number == 7.0
def test_thousands_us():         assert parse_value("1,320", ".").number == 1320
def test_thousands_eu_ambig():   assert parse_value("1,320", ",").number == 1.32
def test_censored_lt():
    v = parse_value("< 140", ","); assert (v.number, v.qualifier) == (140, "<")
def test_indicative_flag():
    v = parse_value("131210 ind)", ","); assert v.number == 131210 and v.indicative
def test_garbage_not_ok():       assert not parse_value("n.d.", ",").ok
def test_range_dash():           assert parse_range("1200 - 1800", ",") == (1200, 1800)
def test_range_gt():             assert parse_range("> 6,4", ",") == (6.4, None)
def test_range_lt():             assert parse_range("< 1,0", ",") == (None, 1.0)

# tests/test_vocab.py
from soilx.vocab import normalize_unit
import pytest
@pytest.mark.parametrize("raw,norm", [
  ("ppm","mg/kg"), ("mg/kg","mg/kg"), ("meq/100g","cmol(+)/kg"), ("meq /100 g","cmol(+)/kg"),
  ("‰","g/kg"), ("mmhos/cm","dS/m"), ("dS/m","dS/m"), ("%","%"), ("kg N/ha","kg/ha"),
  ("g Zn/ha","g/ha"), ("µg Fe/kg","µg/kg"), ("mg P2O5/100 g","mg/100g"),
  ("mmol+/kg","mmol(+)/kg"), ("mmol Ca/l","mmol/l"), ("lb/A","lb/acre"), ("mg C/kg","mg/kg"),
  ("kg/m3","kg/m3"), ("mm","mm"), ("score","1"), (None,"1"), ("meq/meq","1")])
def test_normalize_unit(raw, norm): assert normalize_unit(raw) == norm
def test_unknown_unit(): assert normalize_unit("furlongs") is None
```

- [ ] **Step 3: Run `pytest tests/test_numbers.py tests/test_vocab.py -v`.** Expected: FAIL (ImportError).

- [ ] **Step 4: Implement `vocab.py` and `numbers.py`.**
  - `normalize_unit`: lowercase, collapse whitespace, then strip an element or oxide token between the mass prefix and the `/` (regex `^(kg|g|mg|µg|ug|mmol\+?|mmol)\s+[A-Z][A-Za-z0-9]*\s*/`), then look up a synonym dict. `None` maps to `"1"` (dimensionless).
  - `parse_value`: strip known trailing flags (`ind)`, `ind.`), then a leading qualifier, then remove the thousands separator (the one that is *not* `decimal_separator`) and convert the decimal one to `.`.
  - `PLAUSIBLE` holds at least: pH 0–14, any `%` 0–100, `sand`/`silt`/`clay` 0–100, `CEC` 0–100 in `cmol(+)/kg`, EC 0–50 `dS/m`.

- [ ] **Step 5: Run the tests.** Expected: all PASS.

- [ ] **Step 6: Checkpoint.** Run `pytest -q`. Expected: green. No git.

---

### Task 2: Redacted reports, photo variants, dataset registry

**Files:**
- Create: `scripts/redact_reports.py`, `scripts/make_photo_variants.py`, `eval/datasets.json`
- Output: `reports/agri-italia/AGRI-2022-A6-redacted.pdf`, `reports/eurofins/Eurofins-2024-A6-redacted.pdf`, `reports/photos/{agri-2022-a6,eurofins-2024-a6-p1,pennstate-sample-p1}.jpg`

**Interfaces:**
- Produces: `eval/datasets.json` = list of `{"id", "inputs": [paths], "gold": "eval/gold/<id>.json", "split": "dev"|"heldout", "pages": [ints] | null, "kind": "pdf"|"photo"}` with ids `agri-2022-a6` (dev), `eurofins-2024-a6` (dev), `pennstate-sample` (heldout), `agri-2022-a6-photo` (dev, pages [1]), `eurofins-2024-a6-p1-photo` (dev, pages [1]), `pennstate-sample-photo` (heldout, pages [1]). `pages` restricts the gold to those source pages.

- [ ] **Step 1: Write `redact_reports.py`.** It uses `page.search_for(text)` + `add_redact_annot(rect, fill=(0,0,0))` + `apply_redactions()`, plus rect-based redaction for signature/stamp areas. Strings to redact:
  - **AGRI:** the client farm name, the plot name, the sampling company, the analyst's name, plus the analyst's signature stamp.
  - **Eurofins, all pages:** the client number, client company, contact person, street address and town, the sampler's name and phone number, plus the signature drawing at the bottom right of pages 1, 3, 5, 7.
  - (The exact strings live in a gitignored local file, never in the repo.)

  Lab names, lab addresses and lab sample IDs stay (they are needed metadata). Use `search_for` with both the single- and double-space variants as printed.
- [ ] **Step 2: Run it, then verify.**
  - `python -c` assert: none of the redacted strings appear in `page.get_text()` of any output page.
  - Render page 1 of each output to PNG in the scratchpad and inspect it visually: black boxes cover the names and signatures, and every measurement is still readable.
  - Show the user the two page-1 renders before going on. This is a user checkpoint.
- [ ] **Step 3: Write `make_photo_variants.py`.** Use OpenCV with a fixed seed: render the page at 200 dpi, apply a perspective warp (corner jitter ≤ 4 % of width), a 3° rotation, a shadow gradient, Gaussian blur σ=0.8, and JPEG quality 70. Run it for AGRI p1, Eurofins p1 and Penn State p1 (from the redacted PDFs).
- [ ] **Step 4: Write `eval/datasets.json`** as specified in Interfaces.
- [ ] **Step 5: Checkpoint.** Output files exist, and the visual check has been confirmed by the user.

---

### Task 3: Gold answer keys (before any model run)

**Files:**
- Create: `eval/gold/agri-2022-a6.json`, `eval/gold/eurofins-2024-a6.json`, `eval/gold/pennstate-sample.json`, `eval/GOLD_GUIDELINES.md`, `tests/test_gold.py`

**Interfaces:**
- Produces the gold format:

```jsonc
{"doc": "agri-2022-a6", "decimal_separator": ",",
 "report": {"lab_name": "...", "language": "it", "lab_sample_id": "IT30415", "sampling_date": "2022-02-10", "depth_cm": null},
 "measurements": [{"page": 1, "label": "Potassio sc. K", "analyte": "K", "pool": "exchangeable",
                   "method": "bacl2", "kind": "measured", "value": "440", "unit": "mg/kg",
                   "expressed_as": null, "optional": false}],
 "advice": [{"page": 2, "category": "fertilizer_rate", "nutrient": "K2O", "amount": "230", "unit": "kg/ha"}],
 "blanks": [{"page": 1, "analyte": "OM"}]}
```

- `unit` is the **normalized** unit. `value` is raw as printed. `optional: true` marks borderline items: figure-derived numbers on Eurofins p5, and narrative numbers. They are not counted against recall if missed, and not counted as hallucination if extracted.

- [ ] **Step 1: Write `GOLD_GUIDELINES.md`** (≤ 1 page), restating DESIGN §1 scope as annotation rules:
  - measured vs derived;
  - lab ratings attach to the measurement;
  - recommendations are advice;
  - bar-only ratings are excluded;
  - blanks are listed under `blanks`;
  - Eurofins p1/p2 per-ha and score values are `derived`, and p7 values are `measured`;
  - Penn State oxide lb/A values are `derived` with `expressed_as`, and the lab-results row is `measured`.
- [ ] **Step 2: Transcribe the three keys by reading the source PDFs (page renders), not any extractor output.**
  - AGRI: 22 measurements.
  - Penn State: 5 derived + 10 measured. Blanks: OM, NO3_N, EC. Advice: 4 recommendations + 2 message blocks.
  - Eurofins: p1–p2 results, p7 table, p4/p6 narrative numbers (optional), p2/p3 recommendations as advice.
- [ ] **Step 3: Write `tests/test_gold.py`.** For every gold file:
  - analyte ∈ `ANALYTES`, pool ∈ `POOLS`, method ∈ `METHOD_CODES ∪ {None}`;
  - `normalize_unit` is idempotent on `unit`;
  - `parse_value(value, decimal_separator).ok`;
  - no duplicate `(page, analyte, pool, kind, unit, value)`.

  Run `pytest tests/test_gold.py -v`. Expected: PASS.
- [ ] **Step 4: Spot-check with the user.** Produce a two-column page render + gold table for AGRI and 20 random Eurofins rows, and ask the user to confirm. Record "spot-checked by the author on 2026-11-29" in `GOLD_GUIDELINES.md` only after they confirm.
- [ ] **Step 5: Checkpoint.**

---

### Task 4: Ingest

**Files:**
- Create: `src/soilx/ingest.py`, `tests/test_ingest.py`

**Interfaces:**
- Produces:
  - `Line(id: str, page: int, text: str, bbox: tuple[float, float, float, float])`, with bbox normalized
  - `Page(number: int, width_pt: float, height_pt: float, png: bytes, lines: list[Line])`
  - `Document(source: list[str], input_kind: Literal["pdf_text","pdf_scanned","image"], pages: list[Page])` with method `line(id) -> Line | None`
  - `load_document(paths: list[str], pages: list[int] | None = None) -> Document`. Several image paths become pages in argument order. A page with fewer than 5 characters of text counts as scanned.
  - `IMAGE_LONG_EDGE_PX = 1568`

- [ ] **Step 1: Write failing tests.** Use real AGRI geometry (redacted copy).
  - `test_agri_value_line`: some line has `text == "440"` and id `p1:L…`, and its bbox y-center ≈ 0.51 ± 0.02.
  - `test_agri_label_line`: a line text starts with `"Potassio sc."`.
  - `test_png_long_edge`: decoded PNG `max(w, h) == 1568`.
  - `test_image_input`: a JPG from Task 2 gives `input_kind == "image"`, 1 page, `lines == []`.
  - `test_scanned_pdf` (Review Focus 4): build a PDF in `tmp_path` by inserting a rendered page PNG into an empty page. Expected: `input_kind == "pdf_scanned"`, `lines == []`.
  - `test_pages_filter`: Eurofins with `pages=[1, 7]` gives 2 pages numbered 1 and 7.
  - `test_unsupported_file`: a `.txt` path raises `ValueError`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement with `pymupdf`.** Use `get_text("dict")` lines, joining spans. Render with `get_pixmap(matrix=…)` scaled so the long edge is 1568. Load images with Pillow and resize to a long edge ≤ 1568.
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Checkpoint.**

---

### Task 5: Schemas

**Files:**
- Create: `src/soilx/schema.py`, `tests/test_schema.py`

**Interfaces:**
- Produces:
  - `LLMReport` with fields `document_type: Literal["soil_test","other"]`, `lab_name`, `lab_country`, `language`, `decimal_separator: Literal[",","."]`, `lab_sample_id`, `client_sample_name`, `depth_from_cm: float|None`, `depth_to_cm: float|None`, `sampling_date`, `report_date` (ISO strings or None).
  - `LLMMeasurement` with fields `analyte` (Literal over `ANALYTES`), `analyte_label`, `pool` (Literal over `POOLS`), `expressed_as: str|None`, `method_raw: str|None`, `method_code` (Literal over `METHOD_CODES` | None), `value_raw: str`, `unit_raw: str|None`, `kind: Literal["measured","derived"]`, `range_raw: str|None`, `rating_raw: str|None`, `rating` (Literal over `RATINGS` | None), `page: int`, `value_line_id: str|None`, `label_line_id: str|None`, `bbox: list[float]|None`, `quote: str`.
  - `LLMAdvice` with fields `category: Literal["fertilizer_rate","lime","organic_matter","timing","general"]`, `nutrient`, `amount_raw`, `amount_unit`, `crop`, `period`, `text`, `page`, `line_ids: list[str]`, `bbox`.
  - `LLMOutput(report, measurements, advice)`.
  - `Proposal` and its parts, exactly the DESIGN §2 JSON (`schema_version="1.0"`, `report`, `measurements[*].value/unit/method/lab_reference/source/review`, `advice`, `issues`), plus `run: RunMeta(model, effort, method, input_tokens, output_tokens, cost_usd, seconds, fallback_used: bool)`.
  - `strict_json_schema(model: type[BaseModel]) -> dict`: Pydantic JSON schema with every object given `additionalProperties: false` and `required` = all its properties, `$defs` kept.

- [ ] **Step 1: Write failing tests.**
  - `test_strict_everywhere`: walk the schema of `LLMOutput`. Every `"type": "object"` node has `additionalProperties is False` and `set(required) == set(properties)`.
  - `test_roundtrip`: a hand-built `Proposal` dumps to JSON and reloads equal.
  - `test_analyte_enum`: `LLMMeasurement(analyte="XYZ", …)` raises `ValidationError`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Checkpoint.**

---

### Task 6: Verifier

**Files:**
- Create: `src/soilx/verify.py`, `tests/test_verify.py`

**Interfaces:**
- Consumes: `Document`, `Line` (Task 4); `LLMOutput`, `Proposal` (Task 5); `parse_value`, `parse_range` (Task 1); `normalize_unit`, `PLAUSIBLE` (Task 1).
- Produces:
  - `verify(doc: Document, out: LLMOutput) -> Proposal` (without `run`)
  - helpers `aligned(label: Line, value: Line) -> bool` and `same_text_value(line_text: str, value_raw: str, decimal_separator) -> bool`

Rules (each failure appends to `review.reasons` and sets `needs_review`):

| Rule | Condition | Reason code |
|---|---|---|
| citation | `value_line_id` exists, is on `page`, and its text contains the value (compare parsed numbers of the numeric tokens in the line) | `citation_failed` |
| alignment | `label_line_id` exists, and either *row*: the y-center of either line lies within the other's y-range, or *column*: x-ranges overlap and label.y1 ≤ value.y0 within 0.08 page height | `label_misaligned` |
| image only | doc has no lines on that page → `grounding="image_only"` | `image_only` |
| parse | `parse_value(...).ok` is False | `unparseable_value` |
| unit | `normalize_unit(unit_raw)` is None | `unknown_unit` |
| range | `(analyte, unit)` in `PLAUSIBLE` and the number is outside it | `implausible` |
| texture | sand + silt + clay on the same page with unit `%` sums outside 100 ± 2 | issue `texture_sum` (warning, no review) |
| duplicate | same `(analyte, pool, method_code, kind, unit, page)` with different numbers | `duplicate_conflict` |
| leakage | `analyte_label` or `quote` matches `(?i)recommend\|raccomand\|advies\|dose` or the cited line is cited by any advice item | `possible_advice` |
| analyte | `analyte == "unmapped"` | `unmapped_analyte` |

`source.bbox` = union of the value line's bbox and the label line's bbox when verified, otherwise the model's `bbox`. `grounding` = `verified` when citation passes, `image_only` when there are no lines, else `failed`. Advice citations get the same citation check (`grounding` only, no review status).

- [ ] **Step 1: Write failing tests.** Use real geometry from the redacted AGRI and Penn State PDFs via `load_document`. `make_m(**kw)` builds a valid `LLMMeasurement` with defaults.
  - `test_agri_k_aligned`: label line `Potassio sc.` + value line `440` gives `auto_ok`, `grounding == "verified"`.
  - `test_agri_k_swapped_with_ca`: label `Potassio sc.` + value line `4584` gives `needs_review` with `label_misaligned`.
  - `test_pennstate_column_alignment`: header line `2K` + value line `0.3` gives `auto_ok`.
  - `test_missing_line_id` (Review Focus 3): `value_line_id="p1:L999"` gives `citation_failed`, `grounding == "failed"`, no exception.
  - `test_line_on_other_page` (Review Focus 3): page=1 with a `p2:` line id gives `citation_failed`.
  - `test_wrong_number_in_line`: value `"441"` cited to the `440` line gives `citation_failed`.
  - `test_censored_value`: Eurofins line with `< 140` and `value_raw "< 140"` gives qualifier `<`, number 140.
  - `test_image_only`: a Document with no lines gives `image_only` reason, `needs_review`.
  - `test_unknown_unit`, `test_implausible_ph` (pH 17), `test_texture_issue`, `test_duplicate_conflict`, `test_unmapped`.
  - `test_advice_line_reuse`: a measurement citing a line also cited by advice gives `possible_advice`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Checkpoint.**

---

### Task 7: Prompt, LLM call, pipeline, `soilx extract`

**Files:**
- Create: `src/soilx/prompt.py`, `src/soilx/llm.py`, `src/soilx/pipeline.py`, `src/soilx/cli.py`, `tests/test_llm.py`, `tests/test_cli.py`, `tests/test_live.py`

**Interfaces:**
- Consumes: `Document` (Task 4), `LLMOutput`, `strict_json_schema`, `Proposal`, `RunMeta` (Task 5), `verify` (Task 6).
- Produces:
  - `prompt.SYSTEM_PROMPT: str`
  - `prompt.build_user_content(doc: Document, method: Literal["text","vision"]) -> list[dict]`
    - `vision`: per page an image block (base64 PNG), then a text block `"PAGE {n} LINES\n{id} [x0,y0,x1,y1] {text}\n…"` with 3-decimal coordinates.
    - `text`: per page `"PAGE {n} LINES\n{id} {text}"` only. No images, no coordinates.
    - Both end with the task instruction.
  - `llm.ExtractionError(Exception)`
  - `llm.PRICES: dict[str, tuple[float, float]]` = `{"claude-opus-5-5": (4, 20), "claude-sonnet-5-5": (2, 10), "claude-haiku-5-5": (0.10, 0.50)}` ($/MTok in, out)
  - `llm.call_extractor(doc, model: str, effort: str, method: str, client=None) -> tuple[LLMOutput, RunMeta, str]`. The third element is the raw JSON text. The API call is isolated in `llm._request(client, **kwargs) -> Message` so tests can monkeypatch it.
  - `pipeline.extract(paths: list[str], model="claude-opus-5-5", effort="high", method="vision", pages=None) -> Proposal`
  - CLI: `soilx extract FILE [FILE…] [--model M] [--effort E] [--method vision|text] [--pages 1,7] [-o out.json]`. Default output is `<first file stem>.proposal.json`. Prints a summary (counts: measurements, auto_ok, needs_review, advice, cost).

SYSTEM_PROMPT content (the decisions it must carry; the wording is the implementer's):
- the role;
- DESIGN §1 scope rules (same as `GOLD_GUIDELINES.md`, without mentioning any specific lab);
- copy `value_raw` and `unit_raw` exactly as printed, and never convert;
- cite `value_line_id` and `label_line_id` from the given lines when lines exist, otherwise give `bbox` (0–1) and `quote`;
- leave blank cells out entirely;
- recommendations go in `advice` only;
- report `decimal_separator` from the document's convention;
- use `unmapped` rather than forcing a code;
- `document_type="other"` for non-soil reports.

- [ ] **Step 1: Write failing tests** (no network; monkeypatch `llm._request` to return a fake message object).
  - `test_parses_json_text_block`: a fake message with `stop_reason="end_turn"` and a text block holding a valid `LLMOutput` JSON gives an `LLMOutput`, with `RunMeta.cost_usd` = tokens × PRICES.
  - `test_max_tokens_raises` (Review Focus 2): `stop_reason="max_tokens"` raises `ExtractionError` matching `"max_tokens"`.
  - `test_refusal_raises` (Review Focus 2): `stop_reason="refusal"` raises `ExtractionError` matching `"refusal"`.
  - `test_fallback_params`: the kwargs captured for `claude-opus-5-5` include `fallbacks="default"` and the beta. For `claude-haiku-5-5` they include neither.
  - `test_text_method_has_no_images`: `build_user_content(doc, "text")` contains no `"type": "image"` blocks.
  - `test_cli_writes_utf8` (Review Focus 5): run `cli.main([...])` with a monkeypatched `pipeline.extract` returning a Proposal containing `"µg/kg"` and `"‰"`. Expected: the output file decodes as UTF-8, contains `µg/kg` literally, and the process doesn't crash when `sys.stdout` is a cp1252 `TextIOWrapper`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `_request` uses `client.beta.messages.stream(model=…, max_tokens=64000, system=SYSTEM_PROMPT, messages=[{"role":"user","content":…}], output_config={"effort": effort, "format": {"type":"json_schema","schema": strict_json_schema(LLMOutput)}}, **fallback_kwargs)` and returns `.get_final_message()`.
  - `call_extractor` checks `stop_reason`, takes the text block, validates with `LLMOutput.model_validate_json`, computes cost from usage, and sets `fallback_used` from `usage.iterations` entries of type `fallback_message` (guard for a missing attribute).
  - Catch SDK errors most-specific-first (`AuthenticationError` → clear message; `RateLimitError`/`APIConnectionError` → re-raise after the SDK's own retries).
  - `cli.main` loads `.env` via `dotenv.load_dotenv()`.
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Live smoke test.** `tests/test_live.py::test_agri_haiku` is marked `live`: extract the redacted AGRI with `claude-haiku-5-5`, effort `low`, method `vision`. Assert `document_type == "soil_test"`, ≥ 15 measurements, ≥ 1 `verified`. Run `pytest -m live -v`. Expected: PASS. If the API rejects the schema, fix `strict_json_schema` and record what the API required in a code comment.
- [ ] **Step 6: Checkpoint.** Run `soilx extract reports/agri-italia/AGRI-2022-A6-redacted.pdf --model claude-sonnet-5-5 --effort low` and show the user the summary line.

---

### Task 8: Scoring

**Files:**
- Create: `src/soilx/score.py`, `tests/test_score.py`

**Interfaces:**
- Consumes: `Proposal` (Task 5), gold JSON (Task 3), `parse_value` (Task 1), `Document` (Task 4, for provenance).
- Produces:
  - `DocScore` (dataclass) with counts `gold_required, extracted, correct, wrong_field, hallucinated, extra_in_doc, filled_blanks, advice_leaked, advice_gold, advice_found, auto_ok, auto_ok_wrong, needs_review, wrong_flagged, provenance_ok, provenance_checked, field_correct: dict[str,int], field_total: dict[str,int]`
  - `score_doc(proposal: Proposal, gold: dict, doc: Document | None, pages: list[int] | None = None) -> DocScore`
  - `aggregate(scores: list[DocScore], n_boot=1000, seed=0) -> dict[str, dict]`, giving per metric `{"value", "ci_low", "ci_high"}`, bootstrap over documents. Metrics: `silent_error_rate, precision, recall, review_rate, catch_rate, hallucinated, filled_blanks, advice_leakage, advice_recall, provenance, field_acc_<name>`, as defined in DESIGN §5.

Matching algorithm (pin this; tests depend on it):
1. Restrict gold to `pages` when given (the dataset entry's `pages`; a photo of source page N is scored as page 1 = gold page N, so remap gold page N → 1 for photo datasets).
2. Key each item by `(page, number, qualifier)`. Numbers compare with `math.isclose(rel_tol=1e-9)` after parsing with the gold's `decimal_separator`.
3. **Pass A:** greedily pair predictions to gold items with an equal key and equal `analyte` and normalized `unit`. This is *correct*.
4. **Pass B:** remaining predictions paired to remaining gold items with an equal key only. This is *wrong_field*.
5. Remaining predictions, in order:
   - the number equals a gold advice amount on that page → `advice_leaked`;
   - `(page, analyte)` is in `blanks` → `filled_blanks`;
   - the raw value occurs as a numeric token in the page text (when `doc` is given) → `extra_in_doc`;
   - otherwise → `hallucinated`.
   Optional gold items count as *correct* if matched, and are ignored otherwise.
6. "Wrong" = `wrong_field + advice_leaked + filled_blanks + hallucinated`. `auto_ok_wrong` = wrong items whose review status is `auto_ok`.
7. `field_acc_<name>` for `pool, method, kind, expressed_as` on *correct* pairs.
8. Provenance (digital PDFs only): the predicted `source.bbox` intersects one of `page.search_for(value_raw)` rects (normalized).

- [ ] **Step 1: Write failing tests** with a hand-built gold (3 items + 1 optional + 1 blank + 1 advice) and hand-built proposals.
  - `test_perfect`: precision 1, recall 1, silent 0.
  - `test_swapped_analyte`: K/Ca swapped values → 2 `wrong_field`. With both `auto_ok`, `silent_error_rate == 2/3`.
  - `test_filled_blank`: one extra OM measurement → `filled_blanks == 1`.
  - `test_advice_leak`: a measurement with the advice amount → `advice_leaked == 1`.
  - `test_optional_not_penalized`: missing optional → recall unchanged.
  - `test_censored_must_match_qualifier`: `140` vs gold `< 140` → not *correct*.
  - `test_bootstrap_bounds`: `ci_low ≤ value ≤ ci_high` for every metric.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Checkpoint.**

---

### Task 9: Matrix runner and `soilx eval`

**Files:**
- Create: `src/soilx/matrix.py`, `tests/test_matrix.py`
- Modify: `src/soilx/cli.py` (add the `eval` subcommand)

**Interfaces:**
- Consumes: `extract` (Task 7, or its parts), `score_doc`, `aggregate` (Task 8), `eval/datasets.json` (Task 2).
- Produces:
  - `Config(method: str, model: str, effort: str)` with `name = f"{method}-{model}-{effort}"`
  - `DEFAULT_MATRIX`: method ∈ {text, vision} × the 3 models × effort ∈ {low, high} = 12 configs. The `text` method is skipped for `kind == "photo"` datasets.
  - `run_matrix(configs, datasets, force=False, workers=4) -> list[dict]`. Cache: `results/cache/{config}/{doc}.raw.json` (raw LLM JSON + RunMeta). Proposals go to `results/outputs/{config}/{doc}.json`.
  - `write_report(rows, path="results/RESULTS.md")` and `results/summary.json`.
  - CLI: `soilx eval [--config NAME …] [--split dev|heldout|all] [--force] [--dry-run]`. `--dry-run` prints the planned runs and the estimated cost: tokens are estimated as 1600 per image + 4 chars/token for line text, with output assumed 12k tokens.

`RESULTS.md` layout:
1. one table per split (rows = configs; columns = silent error, precision, recall, review rate, catch rate, hallucinated, filled blanks, leakage, provenance, $/report, s/report), with 95 % CIs shown as `0.97 [0.93–1.00]`;
2. per-document breakdown for the best config;
3. a list of every wrong item for the best config (doc, page, label, predicted vs gold, review status).

- [ ] **Step 1: Write failing tests** with `extract` monkeypatched to return fixtures.
  - `test_cache_hit_skips_call`: a second run makes no `_request` call.
  - `test_photo_skips_text_method`: there is no `text-*` run for photo datasets.
  - `test_report_written`: `RESULTS.md` contains a table header row and every config name.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Use `concurrent.futures.ThreadPoolExecutor(workers)`. A failure in one run (`ExtractionError`) is recorded as a row with `error` and does not abort the matrix.
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Dry run.** Run `soilx eval --split all --dry-run`. Expected: the planned runs are listed. Show them to the user before the real run.
- [ ] **Step 6: Real run.** Run `soilx eval --split dev`, then read `results/RESULTS.md`.
- [ ] **Step 7: Checkpoint.**

---

### Task 10: Iterate on the dev set, then final run including held-out

**Files:**
- Modify: `src/soilx/prompt.py`, `src/soilx/verify.py`, `src/soilx/vocab.py` (only as the error list motivates)
- Create: `results/ITERATIONS.md`

- [ ] **Step 1: Analyze the errors.** From the dev wrong-items list, group errors by cause (prompt rule missing, vocab gap, verifier false positive or negative, gold error). Gold errors are fixed in the gold with a note in `ITERATIONS.md` and confirmed against the PDF render, never against model output.
- [ ] **Step 2: Iterate, at most 3 rounds.** Each round:
  - make one change set;
  - add a unit test for any verifier or vocab change;
  - rerun `soilx eval --split dev --force --config <the 3 vision-high configs>`;
  - log before/after metrics in `ITERATIONS.md`.

  No change may name a specific lab.
- [ ] **Step 3: Final run.** Run `soilx eval --split all --force` with the full matrix. Expected: all runs complete.
- [ ] **Step 4: Name the recommendation.** Pick the cheapest config that meets the DESIGN §5 thresholds on held-out, or state that none does and which threshold fails. Write it at the top of `RESULTS.md`.
- [ ] **Step 5: Checkpoint.**

---

### Task 11: Documentation

**Files:**
- Create: `README.md`, `AI_TOOLS.md`
- Modify: `DESIGN.md` (append "§8 Measured results", a short summary linking `results/RESULTS.md`)

- [ ] **Step 1: Write `README.md`.**
  - What it is (3 lines).
  - Setup: venv, `pip install -e ".[dev]"`, put `ANTHROPIC_API_KEY` in `.env`.
  - `soilx extract` example; `soilx eval` example; tests: `pytest`, `pytest -m live`.
  - Repo map.
  - Reports used, with links: Penn State source URL; the orchard reports provided with the task, included as redacted copies; photo variants are synthetic.
  - Where the outputs and gold are.
  - Headline results table copied from `RESULTS.md`.
  - Known limitations.
- [ ] **Step 2: Write `AI_TOOLS.md`.**
  - Tools: Claude Code in VS Code on Opus 5.5, with skills used (brainstorming, writing-plans, claude-api, executing-plans or subagent-driven), and the Anthropic API as the product's model.
  - Workflow: research → design → plan → TDD tasks.
  - What the AI did vs what the author decided and checked (redaction review, gold spot-check, design approvals).
  - Where AI output was distrusted, and how it was checked: the gold was not made from extractor output; every claim in RESULTS comes from a run.
- [ ] **Step 3: Verify the README from a clean shell.** Run the commands exactly as written: `pip install -e ".[dev]"` in a fresh venv in the scratchpad, `pytest -q`, `soilx extract … --model claude-haiku-5-5 --effort low`. Expected: all succeed.
- [ ] **Step 4: Final checkpoint.** Run `pytest -q` and report. Tell the user the repo is ready for *them* to `git init` and push, and list what to commit (everything except the gitignored originals, `.env` and `results/cache/`).

---

### Task 12 (optional, only if time remains): crop re-read for image-only values

**Files:**
- Modify: `src/soilx/verify.py`, `src/soilx/llm.py`
- Test: `tests/test_verify.py`

**Interfaces:**
- Produces: `reread(doc, measurement, client) -> str | None`. It crops the page PNG to `bbox` with 30 % padding and asks `claude-haiku-5-5` (effort low, schema `{"value_raw": str|null}`) for the value next to `analyte_label`.
- Rule: an `image_only` value whose re-read number equals its own drops the `image_only` reason (grounding stays `image_only`). Any mismatch adds `reread_mismatch`.

- [ ] **Step 1: Write failing tests** with `reread` monkeypatched: `test_reread_match_clears`, `test_reread_mismatch_flags`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Rerun the photo datasets** and update `RESULTS.md` and the README table.
