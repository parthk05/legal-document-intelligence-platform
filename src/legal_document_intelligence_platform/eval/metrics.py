"""Metric functions. Plain maths on plain lists, so each one is easy to check by hand."""

import math
from collections.abc import Sequence


def precision_recall_f1(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    """Precision: of what we flagged, how much was right. Recall: of what was there, how
    much we flagged. F1: their harmonic mean. An empty denominator counts as 0."""
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return precision, recall, f1


def rate(successes: int, total: int) -> float | None:
    """successes / total, or None when there was nothing to measure (never a fake 100%)."""
    return successes / total if total else None


def top_k_hit_rate(ranked: Sequence[Sequence[str]], gold: Sequence[str], k: int) -> float | None:
    """Share of questions whose gold item appears in the top `k` of its ranked list."""
    hits = sum(1 for results, wanted in zip(ranked, gold, strict=True) if wanted in results[:k])
    return rate(hits, len(gold))


def percentile(values: Sequence[float], p: float) -> float | None:
    """Nearest-rank percentile: the smallest value that at least p% of values do not exceed."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def expected_calibration_error(
    confidences: Sequence[float], correct: Sequence[bool], bins: int = 10
) -> float | None:
    """ECE. Group predictions into equal-width confidence bins; in each bin compare the average
    confidence with the actual accuracy; average the gaps weighted by bin size.
    0 means "when it says 90% it is right 90% of the time"."""
    if not confidences:
        return None
    total = len(confidences)
    buckets: list[list[tuple[float, bool]]] = [[] for _ in range(bins)]
    for confidence, is_correct in zip(confidences, correct, strict=True):
        buckets[min(int(confidence * bins), bins - 1)].append((confidence, is_correct))
    error = 0.0
    for bucket in buckets:
        if bucket:
            avg_confidence = sum(c for c, _ in bucket) / len(bucket)
            accuracy = sum(ok for _, ok in bucket) / len(bucket)
            error += len(bucket) / total * abs(avg_confidence - accuracy)
    return error
