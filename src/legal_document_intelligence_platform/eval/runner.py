"""Run a suite against a system, compute the metrics, print a table, save a JSON record."""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from legal_document_intelligence_platform.core.config import Severity
from legal_document_intelligence_platform.core.text import normalize_for_match, quote_in_text
from legal_document_intelligence_platform.eval import metrics
from legal_document_intelligence_platform.eval.dataset import (
    Label,
    Suite,
    System,
    SystemAnswer,
    SystemLabel,
)

TOP_K = 10
HIGH_SEVERITY = {Severity.CRITICAL, Severity.HIGH}


@dataclass(frozen=True)
class Metric:
    name: str
    value: float | None  # None: nothing to measure in this suite
    target: float | None = None  # from PLAN.md section 7
    higher_is_better: bool = True

    @property
    def status(self) -> str:
        if self.target is None:
            return "-"
        if self.value is None:
            return "n/a"
        met = self.value >= self.target if self.higher_is_better else self.value <= self.target
        return "ok" if met else "FAIL"


@dataclass
class Report:
    suite: str
    metrics: list[Metric]
    # Ids of the items behind each imperfect number, so a bad score can be traced to a cause.
    failures: dict[str, list[str]] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {
            "suite": self.suite,
            "created_at": datetime.now(UTC).isoformat(),
            "metrics": {m.name: m.value for m in self.metrics},
            "targets": {m.name: m.target for m in self.metrics if m.target is not None},
            "failures": self.failures,
        }

    def table(self) -> str:
        rows = [("metric", "value", "target", "status")]
        for m in self.metrics:
            value = "n/a" if m.value is None else f"{m.value:.3f}"
            if m.target is None:
                target = ""
            else:
                target = f"{'>=' if m.higher_is_better else '<='} {m.target:g}"
            rows.append((m.name, value, target, m.status))
        widths = [max(len(row[i]) for row in rows) for i in range(4)]
        return "\n".join(
            "  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip()
            for row in rows
        )


def _by_key[T](items: list[T], key: Any, what: str, wanted: list[str]) -> dict[str, T]:
    found = {key(item): item for item in items}
    missing = [w for w in wanted if w not in found]
    if missing:
        raise ValueError(f"system gave no {what} for: {', '.join(missing)}")
    return found


def score_answers(
    suite: Suite, answers: list[SystemAnswer]
) -> tuple[list[Metric], dict[str, list[str]]]:
    by_id = _by_key(answers, lambda a: a.question_id, "answer", [q.id for q in suite.questions])
    pages = {(p.doc, p.page): p.text for p in suite.pages}
    answerable = [q for q in suite.questions if q.expected_answer is not None]
    unanswerable = [q for q in suite.questions if q.expected_answer is None]
    failures: dict[str, list[str]] = {}

    wrong = [
        q.id
        for q in answerable
        if by_id[q.id].not_found
        or normalize_for_match(q.expected_answer or "").lower()
        not in normalize_for_match(by_id[q.id].answer or "").lower()
    ]
    failures["answer_wrong"] = wrong

    misses = [
        q.id
        for q in answerable
        if q.doc is not None
        and not any(
            ref.doc == q.doc and ref.page == q.page for ref in by_id[q.id].retrieved[:TOP_K]
        )
    ]
    failures["retrieval_miss"] = misses

    citations = [(q.id, c) for q in suite.questions for c in by_id[q.id].citations]
    not_verbatim = [
        qid for qid, c in citations if not quote_in_text(c.quote, pages.get((c.doc, c.page), ""))
    ]
    failures["quote_not_verbatim"] = not_verbatim

    hallucinated = [q.id for q in unanswerable if not by_id[q.id].not_found]
    failures["should_have_said_not_found"] = hallucinated
    wrongly_refused = [q.id for q in answerable if by_id[q.id].not_found]
    failures["wrongly_said_not_found"] = wrongly_refused

    latencies = [float(a.latency_ms) for a in answers]
    return [
        Metric("answer_correct", metrics.rate(len(answerable) - len(wrong), len(answerable)), 0.90),
        Metric(
            "gold_page_in_top_10",
            metrics.rate(len(answerable) - len(misses), len(answerable)),
            0.95,
        ),
        Metric(
            "citation_exactness",
            metrics.rate(len(citations) - len(not_verbatim), len(citations)),
            0.99,
        ),
        Metric(
            "not_found_accuracy",
            metrics.rate(len(unanswerable) - len(hallucinated), len(unanswerable)),
            0.95,
        ),
        Metric(
            "answerable_wrongly_refused",
            metrics.rate(len(wrongly_refused), len(answerable)),
            0.0,
            False,
        ),
        Metric("latency_p95_ms", metrics.percentile(latencies, 95), 10_000, False),
    ], failures


def _same_value(gold: Label, pred: SystemLabel) -> bool:
    def norm(v: str | None) -> str | None:
        return None if v is None else normalize_for_match(v).lower()

    return norm(gold.value) == norm(pred.value)


def score_labels(
    suite: Suite, predictions: list[SystemLabel]
) -> tuple[list[Metric], dict[str, list[str]]]:
    keys = [f"{label.doc}/{label.item}" for label in suite.labels]
    predicted = _by_key(predictions, lambda p: f"{p.doc}/{p.item}", "label", keys)
    tp = fp = fn = value_ok = 0
    hs_present = hs_found = 0
    confidences: list[float] = []
    correct: list[bool] = []
    failures: dict[str, list[str]] = {"missed_present": [], "false_alarm": [], "wrong_value": []}
    for label in suite.labels:
        key = f"{label.doc}/{label.item}"
        pred = predicted[key]
        if label.present and pred.present:
            tp += 1
            if _same_value(label, pred):
                value_ok += 1
            else:
                failures["wrong_value"].append(key)
        elif pred.present:
            fp += 1
            failures["false_alarm"].append(key)
        elif label.present:
            fn += 1
            failures["missed_present"].append(key)
        if label.present and label.severity in HIGH_SEVERITY:
            hs_present += 1
            hs_found += pred.present
        confidences.append(pred.confidence)
        correct.append(
            pred.present == label.present and (not label.present or _same_value(label, pred))
        )
    precision, recall, f1 = metrics.precision_recall_f1(tp, fp, fn)
    return [
        Metric("label_precision", precision),
        Metric("label_recall", recall),
        Metric("label_f1", f1),
        Metric("high_severity_recall", metrics.rate(hs_found, hs_present), 0.90),
        Metric("value_accuracy_when_found", metrics.rate(value_ok, tp)),
        Metric(
            "calibration_error_ece",
            metrics.expected_calibration_error(confidences, correct),
            0.05,
            False,
        ),
    ], failures


def run_suite(suite: Suite, system: System) -> Report:
    answer_metrics, answer_failures = score_answers(suite, system.answer(suite))
    label_metrics, label_failures = score_labels(suite, system.label(suite))
    failures = {**answer_failures, **label_failures}
    return Report(
        suite.name, answer_metrics + label_metrics, {k: v for k, v in failures.items() if v}
    )


def save_report(report: Report, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}_{report.suite}.json"
    path.write_text(json.dumps(report.to_json(), indent=2), encoding="utf-8")
    return path
