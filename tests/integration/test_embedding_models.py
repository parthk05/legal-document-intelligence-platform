"""Runs the REAL BGE models (free, but ~4.5 GB downloaded once and ~5 GB of memory).

Needs sentence-transformers, so run it where the `ml` group is installed, e.g. in the worker
container (see PROGRESS.md). It is skipped on a machine without it.
"""

import time
from pathlib import Path

import pytest

pytest.importorskip("sentence_transformers")

from legal_document_intelligence_platform.core.config import load_models_config  # noqa: E402
from legal_document_intelligence_platform.enrich.embedder import BgeM3Embedder, cosine  # noqa: E402
from legal_document_intelligence_platform.retrieval.reranker import BgeReranker  # noqa: E402

pytestmark = pytest.mark.integration

MODELS = load_models_config(Path(__file__).parents[2] / "config")
ENGLISH = "Either party may terminate this agreement by giving thirty days written notice."
HINDI = "कोई भी पक्ष तीस दिन का लिखित नोटिस देकर इस समझौते को समाप्त कर सकता है।"
UNRELATED = "The recipe needs two cups of flour and a pinch of salt."


@pytest.fixture(scope="module")
def embedder() -> BgeM3Embedder:
    return BgeM3Embedder(MODELS.embedding)


@pytest.fixture(scope="module")
def reranker() -> BgeReranker:
    return BgeReranker(MODELS.reranker)


def test_hindi_matches_its_english_paraphrase_better_than_an_unrelated_sentence(
    embedder: BgeM3Embedder,
) -> None:
    started = time.perf_counter()
    english, hindi, unrelated = embedder.embed([ENGLISH, HINDI, UNRELATED])
    seconds = time.perf_counter() - started  # includes the one-off model load

    same_meaning, different = cosine(english, hindi), cosine(english, unrelated)
    print(f"\nembed 3 sentences (with model load): {seconds:.1f}s")  # noqa: T201
    print(f"cosine EN~HI paraphrase {same_meaning:.3f}  EN~unrelated {different:.3f}")  # noqa: T201
    assert len(english) == 1024
    assert abs(cosine(english, english) - 1.0) < 1e-3  # unit length
    assert same_meaning > different + 0.1


def test_embedding_speed_on_cpu(embedder: BgeM3Embedder) -> None:
    clause = (ENGLISH + " ") * 12  # roughly 200 words, a typical clause
    embedder.embed([clause])  # warm up
    started = time.perf_counter()
    embedder.embed([clause] * 8)  # one batch
    seconds = time.perf_counter() - started
    print(f"\nembed 8 clauses of ~200 words: {seconds:.1f}s ({seconds / 8:.2f}s each)")  # noqa: T201
    assert seconds < 120  # a generous ceiling: this is a measurement, not a performance test


def test_reranker_prefers_the_relevant_clause_and_scores_are_zero_to_one(
    reranker: BgeReranker,
) -> None:
    passages = [UNRELATED, ENGLISH, "The tenant shall pay rent on the first day of every month."]
    started = time.perf_counter()
    scores = reranker.score("How much notice is needed to end the agreement?", passages)
    print(f"\nrerank 3 passages (with model load): {time.perf_counter() - started:.1f}s")  # noqa: T201
    print(f"scores {[round(s, 3) for s in scores]}")  # noqa: T201
    assert scores.index(max(scores)) == 1
    assert all(0.0 <= s <= 1.0 for s in scores)
    # A scale check: the relevant clause is clearly high and irrelevant ones clearly low.
    # (A double sigmoid once squeezed everything into 0.5 to 0.73, which this catches.)
    assert scores[1] > 0.8
    assert scores[0] < 0.2 and scores[2] < 0.2
