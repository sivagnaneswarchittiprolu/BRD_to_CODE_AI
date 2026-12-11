"""Shared state for the per-requirement graph (A2 → A5 with the judge loop)."""
from typing import Optional
from typing_extensions import TypedDict
from schemas import Requirement, RetrievedFunction, CodeArtifact, Verdict


class GraphState(TypedDict, total=False):
    requirement: Requirement
    retrieved: list[RetrievedFunction]
    artifact: Optional[CodeArtifact]
    verdict: Optional[Verdict]
    attempts: int
