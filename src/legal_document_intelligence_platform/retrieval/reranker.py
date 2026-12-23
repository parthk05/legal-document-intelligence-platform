"""Re-scoring the best search hits by reading query and passage together (D-005)."""

from collections.abc import Sequence
from typing import Any, Protocol

from legal_document_intelligence_platform.core.config import LocalModel
from legal_document_intelligence_platform.core.text import simple_tokens


class Reranker(Protocol):
    model_name: str

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        """A relevance score between 0 and 1 per passage, in the same order.

        Scores are on a fixed scale, so a floor such as "answer only if the best passage
        scores at least 0.3" means the same thing on every question.
        """
        ...


class BgeReranker:
    """BAAI/bge-reranker-v2-m3 as a cross-encoder, on the CPU. Loads on first use."""

    def __init__(self, settings: LocalModel, device: str = "cpu") -> None:
        self.model_name = settings.model
        self._batch_size = settings.batch_size
        self._max_length = settings.max_seq_length
        self._device = device
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is None:
            from sentence_transformers import CrossEncoder

            self._model = CrossEncoder(
                self.model_name, device=self._device, max_length=self._max_length
            )
        return self._model

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        if not passages:
            return []
        from torch.nn import Sigmoid

        # The model's raw output is any real number. Asking for the sigmoid HERE, explicitly,
        # gives scores between 0 and 1. (Applying a second sigmoid on top squeezed every
        # score into 0.5 to 0.73; the real-model test caught it.)
        scores = self._load().predict(
            [(query, passage) for passage in passages],
            batch_size=self._batch_size,
            activation_fn=Sigmoid(),
            show_progress_bar=False,
        )
        return [min(1.0, max(0.0, float(score))) for score in scores]


class FakeReranker:
    """Scores by the share of the query's words found in the passage."""

    model_name = "fake-overlap-reranker"

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        wanted = set(simple_tokens(query))
        if not wanted:
            return [0.0 for _ in passages]
        return [len(wanted & set(simple_tokens(p))) / len(wanted) for p in passages]
