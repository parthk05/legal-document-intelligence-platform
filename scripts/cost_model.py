"""Cost per document for the open-model stack: Lean / Base / Premium, USD and INR.

Prices come from config/models.yaml (so a price change there changes this model).
Everything else is an ASSUMPTION written out below; replace each with a measured
number as Phase 1 and 2 produce them. Free local compute (embedding, reranking, OCR)
is shown as minutes, not dollars.

    uv run python scripts/cost_model.py
    uv run python scripts/cost_model.py --fx 90 --reviewer-hourly-inr 1500
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
# Output tokens include hidden "thinking". Multiplier on the visible answer, by effort.
# ASSUMPTION: the smoke test only measured `low` on a tiny clause (see PROGRESS.md).
THINKING = {"low": 1.5, "medium": 3.0, "high": 6.0}


@dataclass(frozen=True)
class Job:
    """One kind of LLM call. `per` says what multiplies `calls` for one document."""

    task: str
    calls: float  # calls per unit
    per: str  # "doc", "page10", "finding", "question"
    tokens_in: int
    visible_out: int


JOBS = [
    Job("doc_metadata", 1, "doc", 2000, 300),
    Job("structure_assist", 1, "page10", 3000, 800),
    Job("clause_classification", 1, "page10", 2500, 400),
    Job("summary", 1, "doc", 18000, 800),
    Job("playbook_extraction", 10, "doc", 3000, 600),  # 10 playbook items
    Job("absence_sweep", 1, "doc", 18000, 1000),
    Job("review_verifier", 1, "finding", 1500, 500),
    Job("review_context", 1, "finding", 2500, 400),
    Job("review_challenger", 1, "challenged", 3500, 800),
    Job("review_briefing", 1, "human", 3000, 800),
    Job("chat_answer", 1, "question", 4000, 400),
]


@dataclass(frozen=True)
class Scenario:
    name: str
    findings_per_doc: float
    challenged_share: float  # findings sent to the challenger agent
    human_share: float  # findings a person must read
    questions_per_doc: float
    tier_override: dict[str, str]  # task -> tier


LEAN = Scenario("Lean", 6, 0.20, 0.10, 3, {})
BASE = Scenario("Base", 8, 0.50, 0.20, 5, {})
PREMIUM = Scenario(
    "Premium",
    10,
    1.00,
    0.35,
    8,
    {"playbook_extraction": "hard", "absence_sweep": "hard", "review_verifier": "hard"},
)


def load_config() -> tuple[dict[str, dict[str, str]], dict[str, str], dict[str, float]]:
    cfg = yaml.safe_load((ROOT / "config" / "models.yaml").read_text(encoding="utf-8"))
    tasks = {
        k: {"tier": v["tier"], "effort": v.get("reasoning_effort", "low")}
        for k, v in cfg["tasks"].items()
    }
    tiers = {k: f"{v['provider']}/{v['model']}" for k, v in cfg["tiers"].items()}
    prices: dict[str, float] = {}
    for key, p in cfg["prices"].items():
        prices[key + ":in"] = p["input"]
        prices[key + ":out"] = p["output"]
    return tasks, tiers, prices


def doc_cost_usd(sc: Scenario, pages: int, price_mult: float = 1.0) -> tuple[float, float]:
    """Return (llm_usd, human_findings) for one document."""
    tasks, tiers, prices = load_config()
    units = {
        "doc": 1.0,
        "page10": pages / 10,
        "finding": sc.findings_per_doc,
        "challenged": sc.findings_per_doc * sc.challenged_share,
        "human": sc.findings_per_doc * sc.human_share,
        "question": sc.questions_per_doc,
    }
    # Context grows with the document: whole-document jobs scale with page count.
    scale = pages / 30
    total = 0.0
    for job in JOBS:
        t = tasks[job.task]
        model = tiers[sc.tier_override.get(job.task, t["tier"])]
        n = job.calls * units[job.per]
        tin = job.tokens_in * (scale if job.task in ("summary", "absence_sweep") else 1)
        tout = job.visible_out * THINKING[t["effort"]]
        total += n * (tin * prices[model + ":in"] + tout * prices[model + ":out"]) / 1e6
    return total * price_mult, sc.findings_per_doc * sc.human_share


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pages", type=int, default=30)
    ap.add_argument("--fx", type=float, default=88.0, help="INR per USD (ASSUMPTION)")
    ap.add_argument("--reviewer-hourly-inr", type=float, default=1000.0)
    ap.add_argument("--minutes-per-finding", type=float, default=4.0)
    a = ap.parse_args()

    def human_inr(findings: float) -> float:
        return findings * a.minutes_per_finding / 60 * a.reviewer_hourly_inr

    print(
        f"Assumptions: {a.pages} pages/doc, INR {a.fx}/USD, reviewer INR "
        f"{a.reviewer_hourly_inr}/h, {a.minutes_per_finding} min per finding read."
    )
    print("Prices from config/models.yaml (gpt-oss: Groq page 2026-12-21).\n")
    print(f"{'Scenario':<9}{'LLM USD':>10}{'LLM INR':>10}{'Human INR':>11}{'Total INR':>11}")
    for sc in (LEAN, BASE, PREMIUM):
        usd, hf = doc_cost_usd(sc, a.pages)
        print(
            f"{sc.name:<9}{usd:>10.4f}{usd * a.fx:>10.2f}{human_inr(hf):>11.2f}"
            f"{usd * a.fx + human_inr(hf):>11.2f}"
        )

    print("\nSensitivity (Base, total INR per document)")
    print(f"{'pages':>6}{'price x1':>10}{'price x2':>10}{'price x4':>10}")
    for pages in (10, 30, 100, 300):
        row = []
        for m in (1, 2, 4):
            usd, hf = doc_cost_usd(BASE, pages, m)
            row.append(usd * a.fx + human_inr(hf))
        print(f"{pages:>6}" + "".join(f"{v:>10.2f}" for v in row))
    print("\nHuman share (Base, 30 pages, total INR per document)")
    for share in (0.05, 0.10, 0.20, 0.40, 0.60):
        sc = replace(BASE, human_share=share)
        usd, hf = doc_cost_usd(sc, a.pages)
        print(f"  human reads {share:>4.0%} of findings: {usd * a.fx + human_inr(hf):>8.2f}")

    clauses = a.pages * 2
    print(
        f"\nLocal compute, free in money, not in time: embedding about {clauses} clauses x "
        f"2.3 s = {clauses * 2.3 / 60:.1f} min of CPU per {a.pages}-page document "
        f"(measured 2026-12-24); OCR adds roughly 3 to 6 s per scanned page (ASSUMPTION)."
    )


if __name__ == "__main__":
    main()
