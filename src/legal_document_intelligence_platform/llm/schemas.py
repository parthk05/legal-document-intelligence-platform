"""Output shapes the model must return. Later phases add the real extraction schemas."""

from pydantic import BaseModel, Field


class SmokeExtraction(BaseModel):
    """A tiny extraction used to check that a provider, a model and our parsing work."""

    notice_days: int = Field(description="Days of written notice required to terminate")
    quote: str = Field(description="The exact words in the document that state this")
