"""Intent: Define the data shapes of one log line."""

from pydantic import BaseModel, ConfigDict, Field


class EntityRef(BaseModel):
    """One end of a log triple: an entity type from docs/ontology.md, with its id."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    type: str = Field(min_length=1)
    id: str = Field(min_length=1)
