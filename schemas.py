"""The typed contracts that agents hand to one another.
These ARE the interfaces from the brief — keep them stable; fill in the agents."""
from typing import Literal, Optional
from pydantic import BaseModel, Field

Layer = Literal["frontend", "backend", "shared"]


class Requirement(BaseModel):
    id: str
    title: str
    description: str
    acceptance_criteria: list[str] = Field(default_factory=list)
    source: str = ""                      # provenance: which BRD / section
    layer: Optional[Layer] = None         # set by A2
    confidence: Optional[float] = None    # set by A2


class RetrievedFunction(BaseModel):
    name: str
    layer: Layer
    path: str
    signature: str = ""
    description: str = ""
    score: float = 0.0


class CodeArtifact(BaseModel):
    requirement_id: str
    language: Literal["python", "react"]
    filename: str
    body: str
    notes: str = ""


class Verdict(BaseModel):
    passed: bool
    scores: dict[str, float] = Field(default_factory=dict)
    feedback: str = ""
