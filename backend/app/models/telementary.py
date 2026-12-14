from pydantic import BaseModel, Field


class TelemetryModel(BaseModel):
    distance: float = Field(gt=0)
    unit: str


# Backward-compatible alias for any existing imports of the misspelled class name.
telementary = TelemetryModel
