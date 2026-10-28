import re
from typing import Dict, Any, Tuple, Optional
from app.models import AIProposal, BoardGameCreate
import app.config as config


class AIProviderUnavailableError(Exception):
    pass


class AIService:
    @staticmethod
    def get_proposal(text: str) -> Dict[str, Any]:
        t_lower = text.lower()
        scenario = config.MOCK_SCENARIO

        # 1. Симуляція аварійного збою провайдера (AC-7)
        if "збій" in t_lower or scenario == "error":
            raise AIProviderUnavailableError("AI service timeout or connection refused")

        # 2. Тригери для автоматичних тестів (AC-5, AC-6)
        if "неповн" in t_lower or scenario == "incomplete":
            return {"title": "Неповна гра", "players_min": None, "players_max": None, "duration_minutes": 60}
        if "структурно_хибн" in t_lower or scenario == "invalid_structure":
            return {"title": 12345, "players_min": "багато", "players_max": []}
        if "змістовно_хибн" in t_lower or scenario == "invalid_semantics":
            return {"title": "Хибна гра", "players_min": 10, "players_max": 2, "duration_minutes": 999}

        # 3. Живий аналіз тексту користувача (Мафія, Катан, довільні ігри)
        title = "Нова гра"
        if "мафі" in t_lower or "мафия" in t_lower:
            title = "Мафія"
        elif "катан" in t_lower:
            title = "Катан"
        else:
            title_match = re.search(
                r"(?:гра|гру|додайте|нова гра)\s+([a-zA-Zа-яА-ЯіїєґІЇЄҐ0-9\s]+?)(?:\s+для|\s+на|\s+від|\s+грає|\s*,|\s*$)",
                text,
                re.IGNORECASE,
            )
            if title_match:
                title = title_match.group(1).strip().capitalize()

        # Пошук часу (хв / хвилин / години)
        duration = None
        duration_match = re.search(r"(\d+)\s*(?:хв|хвилин|хвилини)", text, re.IGNORECASE)
        hours_match = re.search(r"(\d+)\s*(?:год|годин|години)", text, re.IGNORECASE)
        if duration_match:
            duration = int(duration_match.group(1))
        elif hours_match:
            duration = int(hours_match.group(1)) * 60

        # Пошук кількості гравців
        p_min, p_max = None, None
        plus_match = re.search(r"(\d+)\s*(?:людей|гравців|осіб|учасників)?\s*\+\s*(\d+)", text, re.IGNORECASE)
        range_match = re.search(r"(\d+)[\s\-–—]+до[\s\-–—]+(\d+)|(\d+)-(\d+)", text)
        single_match = re.search(r"(?:для|рівно|грає|на)\s+(\d+)(?:\s*(?:людей|гравців|осіб|учасників))?", text, re.IGNORECASE)

        if plus_match:
            total = int(plus_match.group(1)) + int(plus_match.group(2))
            p_min = p_max = total
        elif range_match:
            nums = [int(n) for n in range_match.groups() if n is not None]
            p_min, p_max = nums[0], nums[1]
        elif single_match:
            p_min = p_max = int(single_match.group(1))
        elif "катан" in t_lower and not duration_match:
            p_min, p_max, duration, title = 3, 4, 75, "Катан"

        return {
            "title": title,
            "players_min": p_min,
            "players_max": p_max,
            "duration_minutes": duration,
        }

    @staticmethod
    def validate_and_build(proposal_raw: Dict[str, Any]) -> Tuple[Optional[BoardGameCreate], Optional[str]]:
        if not isinstance(proposal_raw, dict):
            return None, "Structural validation failed: proposal must be a JSON object"
        try:
            proposal = AIProposal(**proposal_raw)
        except Exception as e:
            return None, f"Structural validation failed: {str(e)}"

        required_keys = ("title", "players_min", "players_max", "duration_minutes")
        for key in required_keys:
            if getattr(proposal, key, None) is None:
                return None, f"Clarification needed: missing required field '{key}'"

        try:
            valid_record = BoardGameCreate(
                title=proposal.title,
                players_min=proposal.players_min,
                players_max=proposal.players_max,
                duration_minutes=proposal.duration_minutes,
            )
            return valid_record, None
        except Exception as e:
            return None, f"Semantic validation failed: {str(e)}"
