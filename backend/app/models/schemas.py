from typing import Optional, Any
from pydantic import BaseModel, field_validator

class RelevanceClassification(BaseModel):
    """
    Schema for Agent 2 prompt 1 relevance classification.
    """
    relevant: bool

class EventExtraction(BaseModel):
    """
    Schema for Agent 2 prompt 2 structured event extraction.
    """
    relevant: bool = False
    affected_entity: Optional[str] = None
    country: Optional[str] = None
    city: Optional[str] = None
    event_type: str = "unknown"
    severity: Optional[int] = None
    industry: Optional[str] = "general_manufacturing"
    summary: Optional[str] = None
    confidence: Optional[float] = None

    @field_validator("severity", mode="before")
    @classmethod
    def clamp_severity(cls, v: Any) -> Optional[int]:
        if v is None:
            return None
        try:
            val = int(v)
            return max(1, min(10, val))
        except (TypeError, ValueError):
            return None

    @field_validator("country", mode="before")
    @classmethod
    def clean_country(cls, v: Any) -> Optional[str]:
        if not v:
            return None
        val = str(v).strip().upper()
        return val if len(val) == 2 else None

    @field_validator("event_type", mode="before")
    @classmethod
    def validate_event_type(cls, v: Any) -> str:
        allowed_events = {
            'factory_shutdown', 'port_closure', 'trade_restriction', 
            'natural_disaster', 'labor_unrest', 'financial_distress', 
            'regulatory_action'
        }
        if not v:
            return 'unknown'
        val = str(v).strip().lower()
        return val if val in allowed_events else 'unknown'

    @field_validator("confidence", mode="before")
    @classmethod
    def validate_confidence(cls, v: Any) -> Optional[float]:
        if v is None:
            return None
        try:
            val = float(v)
            return val if 0.0 <= val <= 1.0 else None
        except (TypeError, ValueError):
            return None

    @field_validator("industry", mode="before")
    @classmethod
    def validate_industry(cls, v: Any) -> Optional[str]:
        allowed_industries = {
            'specialty_chemicals', 'resins_and_polymers', 'printed_circuit_boards',
            'structural_steel', 'industrial_bearings', 'hydraulic_components',
            'rare_earth_elements', 'pharmaceutical_apis', 'electronic_sensors',
            'rubber_compounds', 'optical_components', 'specialty_textiles',
            'general_manufacturing', 'logistics_and_shipping'
        }
        if not v:
            return 'general_manufacturing'
        val = str(v).strip().lower()
        return val if val in allowed_industries else 'general_manufacturing'

class EntityResolution(BaseModel):
    """
    Schema for Agent 3 prompt 3 entity resolution.
    """
    match_found: bool
    matched_node_id: Optional[str] = None
    confidence: float = 0.0
    reason: Optional[str] = None

    @field_validator("confidence", mode="before")
    @classmethod
    def validate_confidence(cls, v: Any) -> float:
        if v is None:
            return 0.0
        try:
            val = float(v)
            return max(0.0, min(1.0, val))
        except (TypeError, ValueError):
            return 0.0
