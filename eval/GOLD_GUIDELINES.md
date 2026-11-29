# Annotation guidelines (answer keys)

These rules define what the answer keys in `eval/gold/` contain. They restate the scope in
DESIGN.md §1. The extractor's system prompt follows the same rules, written generically: it
mentions no specific lab.

**How the keys were made.** They were transcribed from the source PDFs (page renders) before any
extractor run and never from model output. Corrections made during evaluation are logged in
`results/ITERATIONS.md` and checked against the PDF.

## What is a measurement

Any numeric result the lab printed **for this soil sample**:
- table cells;
- values printed next to bar charts;
- results stated in the lab's explanatory text, e.g. "P-supplying capacity is 15".

These are **not** measurements:
- target ranges (they go in `lab_reference`);
- recommendation amounts (they are advice);
- generic thresholds in explanatory text, e.g. "above 310 lbs P₂O₅/acre", "risk greatest at 10-20 % clay";
- assumed crop yields;
- projections (e.g. the organic-matter level expected after a year);
- dates and IDs;
- numbers read from charts or figures.

**Blank cells.** If the lab printed a test name with no value, list it under `blanks`. The
extractor must output nothing for it.

**Optional items.** Borderline items are marked `"optional": true`. Missing one doesn't lower
recall, and extracting one doesn't count as an error. Examples: figure-area numbers, narrative
numbers, and a value repeated in a summary block.

## kind

- `measured`: the lab analysed it.
- `derived`: the lab calculated it from other results, such as per-hectare stocks, ratios,
  % saturation, CEC by summation, and oxide-form lb/acre values. If a lab states that a page's
  results are calculated from an analysis table elsewhere in the report, every value on that page
  is `derived`.

## analyte and pool

- `analyte` is the element or property code from `src/soilx/vocab.py`. Use `unmapped` if nothing fits.
- `pool` says which fraction of it was measured:

| Printed as | pool |
|---|---|
| total / Kjeldahl N, organic matter, organic C, total carbonate, "total … stock" as a concentration | `total` |
| "available" / "assimilable" / Olsen P / DTPA micronutrients / B / active lime | `extractable` |
| "exchangeable" cations (any extractant, including Mehlich-3 cations in meq/100 g) | `exchangeable` |
| "plant-available" (labs that use this term, e.g. 0.01 M CaCl₂ extraction) | `plant_available` |
| "soil stock" per area or as a reserve fraction | `soil_stock` |
| "supplying capacity" | `supplying_capacity` |
| "% saturation" of the CEC | `saturation` |
| ratios (C/N, Mg/K, SOC/SOM, fungal/bacterial) | `ratio` |
| texture, bulk density, water retention, structure scores | `physical` |
| microbial biomass or activity, fungal or bacterial biomass | `biological` |
| pH, EC/salinity, CEC | `other` |

## Values and units

- `value` is exactly as printed, including qualifiers and flags: `"< 140"`, `"131210 ind)"`, `"8,24"`.
- `unit` is the normalized unit (`normalize_unit` in vocab.py), with factor-1 renames only. Units
  that include an element (`kg N/ha`) drop the element; an oxide goes in `expressed_as`.
  Dimensionless values (pH, ratios, scores) use `"1"`.
- `method` is filled only when the report states the method for that value. Otherwise it is `null`.

## Advice

The `advice` list holds fertilizer, lime and organic-matter recommendations (with amount and
unit), timing advice, and general explanatory guidance (one `general` item per page). Advice
amounts are listed so that scoring can detect advice that leaks into the measurements.

## Spot-check

The author compared a spot-check sheet against the PDFs: all 22 AGRI rows and 20 randomly chosen
Eurofins rows (seed 1). Confirmed on 2026-11-29, with no corrections.

## Rating bars (v1.1)

**Scales.** `scales` lists each page's bar-chart header labels in low → high order.

**Bars.** A measurement's `bar` holds the header label(s) whose column the bar ends in.
- The labels were read by eye from 200-dpi crops of each chart.
- Where a bar ends on a boundary (within about 1 pt of a gridline, or between two labels on a
  chart without gridlines), both labels are accepted.
- Rows without a bar have no `bar` field.

**Cross-check.** Every Eurofins bar was checked against its printed target range. Inside the
range reads "good", below reads a low label, above reads a high label. All 41 agree.

**Disclosure.** The AGRI bar ends had already been measured by code during the feasibility check,
before this annotation. The AGRI bar keys are therefore not fully independent of the measurement
code. The author checked all 12 against an annotated render of the chart (bar ends and category
boundaries marked) and confirmed them on 2026-11-29.
