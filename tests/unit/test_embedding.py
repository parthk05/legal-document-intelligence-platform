import math

import pytest

from legal_document_intelligence_platform.core.config import LocalModel
from legal_document_intelligence_platform.core.text import simple_tokens
from legal_document_intelligence_platform.enrich.embedder import (
    EMBEDDING_DIMENSIONS,
    BgeM3Embedder,
    FakeEmbedder,
    cosine,
)
from legal_document_intelligence_platform.retrieval.reranker import (
    BgeReranker,
    FakeReranker,
    sigmoid,
)

NOTICE = "Either party may terminate this agreement by giving thirty days written notice."
NOTICE_2 = "This agreement may be terminated by either party on thirty days written notice."
RENT = "The tenant shall pay rent on the first day of every month."


def test_embedding_size_matches_the_database_column() -> None:
    from legal_document_intelligence_platform.db.models import EMBEDDING_DIMENSIONS as COLUMN

    assert EMBEDDING_DIMENSIONS == COLUMN == 1024


def test_fake_embedder_is_deterministic_and_unit_length() -> None:
    embedder = FakeEmbedder()
    first, second = embedder.embed([NOTICE]), embedder.embed([NOTICE])
    assert first == second
    assert len(first[0]) == 1024
    assert math.isclose(sum(v * v for v in first[0]), 1.0)
    assert embedder.embed([]) == []
    assert len(embedder.embed(["", "   "])) == 2  # blank text does not crash or give NaN


def test_fake_embedder_puts_similar_texts_closer() -> None:
    notice, notice_2, rent = FakeEmbedder().embed([NOTICE, NOTICE_2, RENT])
    assert cosine(notice, notice_2) > cosine(notice, rent)


def test_fake_reranker_ranks_the_matching_passage_first() -> None:
    reranker = FakeReranker()
    scores = reranker.score("terminate notice thirty days", [RENT, NOTICE])
    assert scores[1] > scores[0]
    assert all(0.0 <= s <= 1.0 for s in scores)
    assert reranker.score("anything", []) == []
    assert reranker.score("", [NOTICE]) == [0.0]


def test_sigmoid_maps_any_logit_into_zero_to_one() -> None:
    assert sigmoid(0.0) == 0.5
    assert 0.0 < sigmoid(-5.0) < 0.01 and 0.99 < sigmoid(5.0) < 1.0
    assert sigmoid(-1000.0) == 0.0 and sigmoid(1000.0) == 1.0  # no OverflowError


def test_tokens_split_hindi_on_spaces_and_the_danda() -> None:
    assert simple_tokens("समझौते को समाप्त करें।") == ["समझौते", "को", "समाप्त", "करें"]


def test_real_models_are_not_loaded_until_first_use() -> None:
    """Building them must be instant and must not import torch, so the API stays light."""
    settings = LocalModel(model="BAAI/bge-m3", batch_size=8)
    embedder = BgeM3Embedder(settings)
    reranker = BgeReranker(settings)
    assert embedder._model is None and reranker._model is None  # noqa: SLF001
    assert embedder.embed([]) == [] and reranker.score("q", []) == []  # still no model loaded
    assert embedder._model is None  # noqa: SLF001


@pytest.mark.parametrize("bad", [0, -1])
def test_batch_size_must_be_positive(bad: int) -> None:
    with pytest.raises(ValueError, match="greater than 0"):
        LocalModel(model="m", batch_size=bad)
