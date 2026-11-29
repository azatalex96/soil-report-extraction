"""Run model/method configurations over the datasets, cache responses, score, and write results/."""
from __future__ import annotations

import hashlib
import json
import math
import statistics
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from soilx.ingest import load_document
from soilx import llm as _llm
from soilx.llm import PRICES, ExtractionError, call_extractor
from soilx.prompt import SYSTEM_PROMPT
from soilx.schema import LLMOutput, RunMeta
from soilx.score import DocScore, aggregate, score_doc
from soilx.verify import verify

ROOT = Path(__file__).resolve().parents[2]
IMAGE_TOKENS_PER_PAGE = 1600
ASSUMED_OUTPUT_TOKENS = 12000

# DESIGN.md §5 release thresholds
THRESHOLDS = {
    "silent_error_rate": ("max", 0.005),
    "recall_pdf": ("min", 0.95),
    "recall_photo": ("min", 0.85),
    "hallucinated": ("max", 0),
    "advice_leaked": ("max", 0),
    "provenance": ("min", 0.98),
    "review_rate": ("max", 0.15),
    "cost_per_report": ("max", 0.50),
    "p95_seconds": ("max", 90.0),
}


def request_fingerprint(doc, config: "Config") -> str:
    """Hash of the exact request sent for (doc, config): system prompt, schema, every text block, image bytes,
    effort and fallback settings. Cached answers are reused only for an identical request.
    max_tokens is excluded: it only caps the output, so a complete answer under a lower cap stays valid."""
    kwargs = dict(_llm._request_kwargs(doc, config.model, config.effort, config.method))
    kwargs.pop("max_tokens", None)

    def stable(obj):
        if isinstance(obj, dict):
            if obj.get("type") == "base64" and "data" in obj:
                return {**obj, "data": hashlib.sha256(obj["data"].encode()).hexdigest()}
            return {k: stable(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [stable(v) for v in obj]
        return obj

    blob = json.dumps(stable(kwargs), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


@dataclass(frozen=True)
class Config:
    method: str
    model: str
    effort: str

    @property
    def name(self) -> str:
        return f"{self.method}-{self.model.removeprefix('claude-')}-{self.effort}"


DEFAULT_MATRIX = [Config(method, model, effort)
                  for method in ("text", "vision")
                  for model in ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
                  for effort in ("low", "high")]


def load_datasets(split: str = "all") -> list[dict]:
    ds = json.loads((ROOT / "eval/datasets.json").read_text(encoding="utf-8"))
    return [d for d in ds if split == "all" or d["split"] == split]


def _planned(configs: list[Config], datasets: list[dict]) -> list[tuple[Config, dict]]:
    return [(c, d) for c in configs for d in datasets if not (c.method == "text" and d["kind"] == "photo")]


def _page_map(d: dict) -> dict[int, int] | None:
    if d["kind"] == "photo":
        return {d["pages"][0]: 1}
    return {p: p for p in d["pages"]} if d["pages"] else None


def _load(d: dict):
    """(input document, text source document). PyMuPDF is not thread-safe: call on the main thread."""
    doc = load_document([str(ROOT / p) for p in d["inputs"]], pages=d["pages"] if d["kind"] == "pdf" else None)
    text_doc = doc if d["kind"] == "pdf" else load_document([str(ROOT / d["text_source"])])
    return doc, text_doc


def cache_path(results_dir: Path, config: Config, d: dict, doc) -> Path:
    return results_dir / "cache" / config.name / f"{d['id']}.{request_fingerprint(doc, config)}.raw.json"


def stale_cache_files(results_dir: Path, configs: list[Config], datasets: list[dict]) -> list[Path]:
    """Cached answers for these configs/datasets whose request no longer matches what would be sent now."""
    current, stale = set(), []
    for d in datasets:
        doc, _ = _load(d)
        for c in configs:
            current.add(cache_path(results_dir, c, d, doc))
    for c in configs:
        for d in datasets:
            for f in sorted((results_dir / "cache" / c.name).glob(f"{d['id']}.*.raw.json")):
                if f not in current:
                    stale.append(f)
    return stale


def run_one(config: Config, d: dict, results_dir: Path, force: bool = False, docs=None) -> dict:
    row = {"config": config.name, "method": config.method, "model": config.model, "effort": config.effort,
           "doc": d["id"], "split": d["split"], "kind": d["kind"], "cached": False, "error": None,
           "meta": None, "score": None}
    doc, text_doc = docs if docs is not None else _load(d)
    cache = cache_path(results_dir, config, d, doc)
    if cache.exists() and not force:
        cached = json.loads(cache.read_text(encoding="utf-8"))
        out, meta = LLMOutput.model_validate_json(cached["raw"]), RunMeta.model_validate(cached["meta"])
        row["cached"] = True
    else:
        try:
            out, meta, raw = call_extractor(doc, config.model, config.effort, config.method)
        except ExtractionError as e:
            row["error"] = str(e)
            return row
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"raw": raw, "meta": meta.model_dump()}, ensure_ascii=False), encoding="utf-8")
    proposal = verify(doc, out)
    proposal.run = meta
    out_path = results_dir / "outputs" / config.name / f"{d['id']}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(proposal.model_dump_json(indent=2), encoding="utf-8")
    gold = json.loads((ROOT / d["gold"]).read_text(encoding="utf-8"))
    row["meta"] = meta
    row["score"] = score_doc(proposal, gold, text_doc=text_doc, page_map=_page_map(d), doc_id=d["id"])
    return row


def run_matrix(configs: list[Config], datasets: list[dict], results_dir: Path = ROOT / "results",
               force: bool = False, workers: int = 4) -> list[dict]:
    plan = _planned(configs, datasets)
    docs = {d["id"]: _load(d) for d in datasets}  # main thread: PyMuPDF is not thread-safe
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(pool.map(lambda cd: run_one(cd[0], cd[1], results_dir, force, docs[cd[1]["id"]]), plan))


def estimate_cost(configs: list[Config], datasets: list[dict]) -> dict:
    system_tokens = len(SYSTEM_PROMPT) / 4
    docs = {d["id"]: load_document([str(ROOT / p) for p in d["inputs"]],
                                   pages=d["pages"] if d["kind"] == "pdf" else None) for d in datasets}
    per_run = []
    for c, d in _planned(configs, datasets):
        doc = docs[d["id"]]
        line_tokens = sum(len(ln.text) + (30 if c.method == "vision" else 8) for p in doc.pages for ln in p.lines) / 4
        image_tokens = IMAGE_TOKENS_PER_PAGE * len(doc.pages) if c.method == "vision" else 0
        tin = system_tokens + line_tokens + image_tokens
        price_in, price_out = PRICES[c.model]
        per_run.append((c.name, d["id"], tin * price_in / 1e6 + ASSUMED_OUTPUT_TOKENS * price_out / 1e6))
    return {"runs": len(per_run), "total_usd": sum(x[2] for x in per_run), "per_run": per_run}


# ------------------------------------------------------------------ report

def _fmt(m: dict | None, pct: bool = True) -> str:
    if m is None or m["value"] is None:
        return "–"
    v = m["value"]
    if m.get("ci_low") is None:
        return f"{v:g}" if not pct else f"{v:.2f}"
    return f"{v:.2f} [{m['ci_low']:.2f}–{m['ci_high']:.2f}]"


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, math.ceil(0.95 * len(s)) - 1)]


def summarize(rows: list[dict]) -> dict[tuple[str, str, str], dict]:
    """(config, split, kind) -> aggregate metrics + cost/latency."""
    groups: dict[tuple[str, str, str], list[dict]] = {}
    for r in rows:
        groups.setdefault((r["config"], r["split"], r["kind"]), []).append(r)
    out = {}
    for key, rs in groups.items():
        ok = [r for r in rs if r["error"] is None]
        scores: list[DocScore] = [r["score"] for r in ok]
        agg = aggregate(scores) if scores else {}
        secs = [r["meta"].seconds for r in ok]
        out[key] = {"agg": agg, "runs": len(rs), "failed": len(rs) - len(ok),
                    "cost_per_report": statistics.mean([r["meta"].cost_usd for r in ok]) if ok else None,
                    "mean_seconds": statistics.mean(secs) if secs else None, "p95_seconds": _p95(secs)}
    return out


def failed_thresholds(s: dict, kind: str) -> list[str]:
    agg = s["agg"]
    if not agg or s["failed"]:
        return ["runs failed" if s["failed"] else "no runs"]
    vals = {"silent_error_rate": agg["silent_error_rate"]["value"], "hallucinated": agg["hallucinated"]["value"],
            "advice_leaked": agg["advice_leaked"]["value"], "review_rate": agg["review_rate"]["value"],
            "cost_per_report": s["cost_per_report"], "p95_seconds": s["p95_seconds"],
            f"recall_{kind}": agg["recall"]["value"]}
    if kind == "pdf":
        vals["provenance"] = agg["provenance"]["value"]
    fails = []
    for name, v in vals.items():
        direction, limit = THRESHOLDS[name]
        if v is None:
            continue
        if (direction == "max" and v > limit) or (direction == "min" and v < limit):
            fails.append(name)
    return fails


def recommend(summary: dict) -> tuple[str | None, str]:
    """Cheapest config meeting every threshold on held-out PDFs; else the best by (silent error, -recall, cost)."""
    held = {k[0]: v for k, v in summary.items() if k[1] == "heldout" and k[2] == "pdf"}
    if not held:
        return None, "no held-out runs yet"
    passing = [(v["cost_per_report"], c) for c, v in held.items() if not failed_thresholds(v, "pdf")]
    if passing:
        cost, best = min(passing)
        n_docs = held[best]["runs"]

        def strict(c):
            value = held[c]["agg"].get("silent_error_rate_strict", {}).get("value")
            return 1.0 if value is None else value
        best_strict = min((c for _, c in passing), key=lambda c: (strict(c), held[c]["cost_per_report"]))
        return best, (f"`{best}` is the cheapest configuration meeting every release threshold on held-out PDFs "
                      f"(${cost:.3f}/report) when a value counts as right by analyte, number and unit. Counting "
                      f"pool and kind too (strict), its silent error rate is {strict(best):.2f}; among the passing "
                      f"configurations the lowest strict rate is {strict(best_strict):.2f} (`{best_strict}`, "
                      f"${held[best_strict]['cost_per_report']:.3f}/report). Caution: the held-out set is "
                      f"{n_docs} PDF document(s), one run each; see README.md for how to read this.")

    def rank(item):
        c, v = item
        a = v["agg"]
        silent = a.get("silent_error_rate", {}).get("value")
        recall = a.get("recall", {}).get("value")
        return (1.0 if silent is None else silent, -(0.0 if recall is None else recall),
                v["cost_per_report"] or 9)
    best, v = min(((c, v) for c, v in held.items() if v["agg"]), key=rank)
    return best, (f"No configuration meets every threshold on held-out PDFs. Best by silent error, then recall, "
                  f"then cost: `{best}`, which misses: {', '.join(failed_thresholds(v, 'pdf'))}.")


def write_report(rows: list[dict], results_dir: Path = ROOT / "results") -> Path:
    results_dir.mkdir(parents=True, exist_ok=True)
    summary = summarize(rows)
    best, why = recommend(summary)
    lines = ["# Results", "", "Generated by `soilx eval`. Metrics are defined in DESIGN.md §5.",
             "",
             "- **silent error / precision** count a value as right when analyte, number (with qualifier), unit "
             "and page match the answer key.",
             "- **strict** variants also require *pool* and *kind* (measured/derived) to match. These two fields "
             "partly depend on annotation policy (see eval/GOLD_GUIDELINES.md), so both views are shown.",
             "- Ratios are ratio-of-sums over values. `[low–high]` is a 95 % bootstrap interval over *documents*, "
             "shown only when there are at least 2 documents; with this few documents intervals are wide.",
             "- **rating** columns score bar-chart ratings (DESIGN.md §3a) on correctly extracted values whose "
             "answer key has a bar: coverage = got any rating; accuracy = share of `verified` ratings matching the "
             "key; silent = `verified` but wrong.",
             "", "## Recommendation", "", why, ""]
    header = ("| config | silent error | silent (strict) | precision | precision (strict) | recall | review rate "
              "| catch rate | halluc. | filled blanks | advice leaked | provenance | kind acc | pool acc "
              "| advice recall | rating cov | rating acc (verified) | rating silent | $/report | s/report | failed |")
    sep = "|" + "---|" * 21
    for split in ("dev", "heldout"):
        for kind in ("pdf", "photo"):
            keys = sorted(k for k in summary if k[1] == split and k[2] == kind)
            if not keys:
                continue
            lines += [f"## {split} — {kind}", "", header, sep]
            for k in keys:
                s, a = summary[k], summary[k]["agg"]
                if not a:
                    lines.append(f"| {k[0]} |" + " – |" * 19 + f" {s['failed']} |")
                    continue
                lines.append(
                    f"| {k[0]} | {_fmt(a['silent_error_rate'])} | {_fmt(a['silent_error_rate_strict'])} | "
                    f"{_fmt(a['precision'])} | {_fmt(a['precision_strict'])} | {_fmt(a['recall'])} | "
                    f"{_fmt(a['review_rate'])} | {_fmt(a['catch_rate'])} | {a['hallucinated']['value']} | "
                    f"{a['filled_blanks']['value']} | {a['advice_leaked']['value']} | {_fmt(a['provenance'])} | "
                    f"{_fmt(a['field_acc_kind'])} | {_fmt(a['field_acc_pool'])} | "
                    f"{_fmt(a['advice_recall'])} | {_fmt(a['rating_coverage'])} | {_fmt(a['rating_accuracy'])} | "
                    f"{a['rating_silent_errors']['value']} | {s['cost_per_report']:.3f} | {s['mean_seconds']:.0f} | "
                    f"{s['failed']} |")
            lines.append("")
    focus = best or (rows[0]["config"] if rows else None)
    if focus:
        lines += [f"## Per document: `{focus}`", "",
                  "| doc | split | extracted | correct | wrong | auto_ok | needs_review | recall | $ | s |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        for r in sorted((r for r in rows if r["config"] == focus), key=lambda r: (r["split"], r["doc"])):
            if r["error"]:
                lines.append(f"| {r['doc']} | {r['split']} | error: {r['error']} |||||||||")
                continue
            sc = r["score"]
            rec = sc.correct_required / sc.gold_required if sc.gold_required else float("nan")
            lines.append(f"| {r['doc']} | {r['split']} | {sc.extracted} | {sc.correct} | {sc.wrong} | {sc.auto_ok} | "
                         f"{sc.needs_review} | {rec:.2f} | {r['meta'].cost_usd:.3f} | {r['meta'].seconds:.0f} |")
        lines += ["", f"## Every wrong value: `{focus}`", "",
                  "| doc | page | category | label | predicted | answer key | review | reasons |",
                  "|---|---|---|---|---|---|---|---|"]
        for r in rows:
            if r["config"] == focus and r["score"]:
                for e in r["score"].errors:
                    lines.append(f"| {e['doc']} | {e['page']} | {e['category']} | {e['label']} | {e['predicted']} | "
                                 f"{e['gold'] or '–'} | {e['review']} | {', '.join(e['reasons'])} |")
        lines.append("")
    path = results_dir / "RESULTS.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    (results_dir / "summary.json").write_text(json.dumps({
        "runs": len(rows),
        "recommendation": {"config": best, "reason": why},
        "by_config": {f"{k[0]}|{k[1]}|{k[2]}": {
            "metrics": {m: v["value"] for m, v in s["agg"].items()},
            "cost_per_report": s["cost_per_report"], "mean_seconds": s["mean_seconds"],
            "p95_seconds": s["p95_seconds"], "failed": s["failed"],
            "failed_thresholds": failed_thresholds(s, k[2])} for k, s in summary.items()},
        "rows": [{"config": r["config"], "doc": r["doc"], "split": r["split"], "error": r["error"],
                  "cost_usd": r["meta"].cost_usd if r["meta"] else None,
                  "seconds": r["meta"].seconds if r["meta"] else None,
                  "fallback_used": r["meta"].fallback_used if r["meta"] else None} for r in rows],
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def run_eval_cli(args) -> int:
    datasets = load_datasets(args.split)
    configs = [c for c in DEFAULT_MATRIX if not args.config or c.name in args.config]
    if args.config and len(configs) != len(args.config):
        known = ", ".join(c.name for c in DEFAULT_MATRIX)
        print(f"error: unknown config in {args.config}; known: {known}")
        return 2
    if args.dry_run:
        est = estimate_cost(configs, datasets)
        for name, doc, usd in est["per_run"]:
            print(f"{name:28} {doc:28} ~${usd:.3f}")
        print(f"{est['runs']} runs, estimated upper bound ~${est['total_usd']:.2f} "
              f"(assumes {ASSUMED_OUTPUT_TOKENS} output tokens per run; cached runs cost nothing)")
        return 0
    rows = run_matrix(configs, datasets, force=args.force, workers=args.workers)
    path = write_report(rows)
    spent = sum(r["meta"].cost_usd for r in rows if r["meta"] and not r["cached"])
    errors = [r for r in rows if r["error"]]
    print(f"{len(rows)} runs ({sum(r['cached'] for r in rows)} cached, {len(errors)} failed), "
          f"new spend ${spent:.2f} -> {path}")
    for r in errors:
        print(f"  failed: {r['config']} {r['doc']}: {r['error']}")
    return 0
