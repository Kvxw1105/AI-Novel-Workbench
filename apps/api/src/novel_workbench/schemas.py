from __future__ import annotations

from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    premise: str = Field(default="", max_length=4000)
    genre: str = Field(default="", max_length=120)


class ChapterUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    canon_text: str = Field(max_length=2_000_000)
    expected_revision: int = Field(ge=0)


class CandidateCreate(BaseModel):
    instruction: str = Field(min_length=1, max_length=4000)

