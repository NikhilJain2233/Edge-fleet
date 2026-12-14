from pydantic import BaseModel, Field


class TelemetryModel(BaseModel):
    distance: float = Field(gt=0)
    unit: str
