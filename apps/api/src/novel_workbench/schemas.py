from __future__ import annotations

from typing import Literal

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


class CandidateBatchCreate(BaseModel):
    instruction: str = Field(min_length=1, max_length=4000)
    count: int = Field(default=2, ge=1, le=3)


class BlueprintCreate(BaseModel):
    source_text: str = Field(min_length=1, max_length=100_000)
    source_format: Literal["markdown", "plain_text"] = "markdown"


class BlueprintCharacterSchema(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    role: str = Field(default="", max_length=500)
    summary: str = Field(default="", max_length=2000)


class BlueprintChapterPlanSchema(BaseModel):
    number: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=300)
    summary: str = Field(default="", max_length=2000)


class NormalizedBlueprint(BaseModel):
    premise: str = Field(min_length=1, max_length=4000)
    characters: list[BlueprintCharacterSchema] = Field(
        default_factory=list, max_length=200
    )
    world_rules: list[str] = Field(default_factory=list, max_length=200)
    chapter_plans: list[BlueprintChapterPlanSchema] = Field(
        min_length=1, max_length=1000
    )

