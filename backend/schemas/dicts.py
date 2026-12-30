"""Validated request contracts for dictionary soft-toggle and batch migration."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class DictStatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: Annotated[bool, Field(strict=True)]


class DictMigrate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    dict_type: str = Field(min_length=1, max_length=32)
    source_code: str = Field(min_length=1, max_length=64)
    target_code: str = Field(min_length=1, max_length=64)
