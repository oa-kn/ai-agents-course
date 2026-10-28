from typing import Dict, Any, Tuple, Optional
from app.models import AIProposal, BoardGameCreate
import app.config as config

class AIProviderUnavailableError(Exception):
    pass

class AIService:
    @staticmethod
    def get_proposal(text: str) -> Dict[str, Any]:
        # У режимі mock поведінка керується конфігурацією або текстом
        scenario = config.MOCK_SCENARIO
        
        # Динамічні тригери з тексту
        if "збій" in text.lower() or scenario == "error":
            raise AIProviderUnavailableError("AI service provider is currently offline")
        if "неповн" in text.lower() or scenario == "incomplete":
            return {"title": "Неповна гра", "players_min": None, "players_max": None, "duration_minutes": 30}
        if "структурно_хибн" in text.lower() or scenario == "invalid_structure":
            return {"title": 12345, "players_min": "багато", "players_max": []}
        if "змістовно_хибн" in text.lower() or scenario == "invalid_semantics":
            return {"title": "Хибна гра", "players_min": 10, "players_max": 2, "duration_minutes": 9999}
            
        # Дефолтний успішний mock
        return {
            "title": "Катан (AI)",
            "players_min": 3,
            "players_max": 4,
            "duration_minutes": 75
        }

    @staticmethod
    def validate_and_build(proposal_raw: Dict[str, Any]) -> Tuple[Optional[BoardGameCreate], Optional[str]]:
        try:
            proposal = AIProposal(**proposal_raw)
        except Exception as e:
            return None, f"Structural validation failed: {str(e)}"

        if None in (proposal.title, proposal.players_min, proposal.players_max, proposal.duration_minutes):
            return None, "Clarification needed: missing required fields"

        try:
            valid_record = BoardGameCreate(
                title=proposal.title,
                players_min=proposal.players_min,
                players_max=proposal.players_max,
                duration_minutes=proposal.duration_minutes
            )
            return valid_record, None
        except Exception as e:
            return None, f"Semantic validation failed: {str(e)}"
