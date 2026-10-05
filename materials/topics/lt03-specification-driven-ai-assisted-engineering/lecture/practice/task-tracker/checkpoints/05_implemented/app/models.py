"""Модель задачі: спільна для всіх ендпоінтів."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Priority = Literal["low", "medium", "high"]


class TaskCreate(BaseModel):
    """Тіло запиту POST /tasks."""

    title: str = Field(min_length=1, max_length=200)
    due_date: date | None = None
    priority: Priority = "medium"
    tags: list[str] = Field(default_factory=list, max_length=5)


class Task(TaskCreate):
    """Збережена задача."""

    id: int


class ParseRequest(BaseModel):
    """Тіло запиту POST /tasks/parse."""

    text: str = Field(min_length=1, max_length=500)

    @field_validator("text")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("текст не може бути порожнім")
        return value


class ParsedTask(Task):
    """Відповідь POST /tasks/parse: задача + яким шляхом і чому її отримано."""

    parsed: bool
    path: Literal["llm", "rules_fallback"]
    reason: str | None = None
    needs_review: bool
