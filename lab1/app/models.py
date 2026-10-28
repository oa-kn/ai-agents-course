from pydantic import BaseModel, Field, model_validator
from typing import Optional

class BoardGameBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=100)
    players_min: int = Field(..., ge=1)
    players_max: int = Field(..., le=20)
    duration_minutes: int = Field(..., ge=5, le=600)

    @model_validator(mode="after")
    def validate_players_range(self):
        if self.players_min > self.players_max:
            raise ValueError("players_min cannot be greater than players_max")
        return self

class BoardGameCreate(BoardGameBase):
    pass

class BoardGame(BoardGameBase):
    id: str

class AIRequest(BaseModel):
    text: str = Field(..., min_length=3)

class AIProposal(BaseModel):
    title: Optional[str] = None
    players_min: Optional[int] = None
    players_max: Optional[int] = None
    duration_minutes: Optional[int] = None
