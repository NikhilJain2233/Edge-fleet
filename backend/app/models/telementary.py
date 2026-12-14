"""Backward-compatible import for the original misspelled module name."""

from app.models.telemetry import TelemetryModel

telementary = TelemetryModel

__all__ = ["TelemetryModel", "telementary"]
