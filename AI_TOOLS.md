# AI tools and workflow

## Tools

| Tool | Used for |
|---|---|
| **Claude Code** (VS Code extension, model Claude Opus 5.5) | Research, design discussion, planning, writing code and tests, running the evaluation |
| Claude Code skills (from the Superpowers plugin and Anthropic's `claude-api` skill) | `brainstorming` (design conversation before code), `writing-plans` (task plan with interfaces and tests), `executing-plans` + `test-driven-development` (red → green per task), `claude-api` (current API and SDK usage: structured outputs, refusal fallbacks, model IDs, prices) |
| A web-fetch sub-agent | Reading the Anthropic structured-outputs documentation when the API rejected the first schema |
| **Claude API** (`claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`) | The product itself: the extraction model being evaluated |

## Workflow

1. **Read the inputs.** Claude Code read the task PDF and the two orchard reports, downloaded the
   Penn State sample report, and listed the traps in each report: separated text layer in AGRI,
   measured vs. derived pages in Eurofins, oxide-form duplicates and blank cells in Penn State.
2. **Design conversation** (brainstorming skill).
   - Claude proposed three ways to build the extractor (page images + numbered text lines;
     text/OCR tokens only; text only) and I chose the first.
   - Claude wrote `DESIGN.md`. I reviewed and approved it.
   - Decisions that were mine: the API provider and language, and publishing **redacted** copies
     of the orchard reports.
3. **Plan** (writing-plans skill). The plan has 12 tasks, each with exact interfaces, the tests
   that prove it, and a "review focus" list of failure modes (decimal-separator ambiguity,
   truncated or refused output, bad citations, scanned PDFs, Windows console encoding). The plan
   is in `docs/superpowers/plans/`.
4. **Build, test-first** (executing-plans + TDD skills). Each task's tests were written first and
   run to watch them fail, then the code was written and the suite re-run. Deviations from the
   plan were logged as explicit rulings. Examples:
   - The API rejected the first structured-output schema ("compiled grammar is too large").
     Claude fetched the documented limits (max 16 union-typed fields), and the model-facing
     schema was changed to have no nullable fields, with vocabularies checked in code instead.
   - The analyte vocabulary gained an element-level `N` code, because `N_total` could not
     describe "N-supplying capacity".
5. **Evaluate.** `soilx eval` runs the matrix. Every number in `results/RESULTS.md` comes from a
   recorded run (raw responses are cached in `results/cache/`).
6. **Independent review.** A fresh Claude Opus sub-agent reviewed the whole project, read-only,
   with no access to the conversation that built it.
   - It wrote probe scripts that fed hand-made adversarial model outputs to the verifier. Five of
     them got a wrong value through as `auto_ok`.
   - It also found results claims that overstated the data (e.g. scoring ignored pool and kind;
     single-document intervals were printed as if precise).
   - Every important finding was fixed test-first, and the docs were corrected. The cached runs
     were re-scored at no cost; only the photo runs were repeated, because the review also found
     a garbled photo instruction. Details: ITERATIONS.md, round 3.

7. **v1.1: rating bars.** The user asked to use the bar charts, especially for AGRI, which prints
   no target ranges.
   - Claude checked feasibility first, rendering the charts and finding the bars and boundaries in
     the page image.
   - It proposed the read-vs-measure design and got approval.
   - It wrote a second plan (`docs/superpowers/plans/2026-11-30-rating-bars.md`) and built it
     test-first.
   - The bar answer keys were read by eye from zoomed renders. AGRI's bar ends had been measured
     during the feasibility check, which is disclosed. The author then checked all 12 against an
     annotated render of the chart and confirmed them.

8. **Second independent review (v1.1).** A fresh Claude Opus sub-agent reviewed the rating-bar
   code read-only.
   - It drew synthetic charts (thick axis lines, side-by-side charts) and re-rendered the real
     PDFs at 29 image sizes.
   - That showed how a wrong `verified` rating could arise on an unseen report, and that
     measurement was fragile to image size.
   - Fixed test-first, then re-scored from the cache at no cost (ITERATIONS.md, round 5).

## What was checked by a person, and why

| Item | Why it wasn't left to the AI | How it was checked |
|---|---|---|
| Redaction of the orchard PDFs | Publishing personal data is irreversible | Programmatic check that no redacted string remains in the text layer, plus the author's visual check of the rendered pages (confirmed) |
| Answer keys (`eval/gold/`) | A key built from model output would make the evaluation circular | Transcribed from the PDF page renders before any extractor run. The author spot-checked 42 rows against the PDFs and confirmed all 12 AGRI bar labels (`eval/GOLD_GUIDELINES.md`) |
| Design and scope decisions | They are product decisions | Approved in conversation before any code was written |

## Where the AI was not trusted

- **The answer keys never came from extractor output.** When a disagreement between the model and
  the key appeared, the key was corrected only after checking the PDF, and every correction is
  logged in `results/ITERATIONS.md`.
- **The design target is not "the model is right" but "a wrong value cannot pass silently".** The
  model's citations are checked by code (cited line contains the number, label and value line
  up on the page), and anything unverifiable is routed to review.
- **The prompt names no lab.** Iterations were driven by the dev set only, and the Penn State
  report was held out from prompt tuning.
