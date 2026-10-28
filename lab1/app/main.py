from fastapi import FastAPI, HTTPException, status
from typing import List
from app.models import BoardGame, BoardGameCreate, AIRequest
from app.storage import JSONStorage
from app.ai_service import AIService, AIProviderUnavailableError
import app.config as config

app = FastAPI(title="Board Games Catalog API")

def get_storage():
    return JSONStorage(config.STORAGE_PATH)

@app.get("/records", response_model=List[BoardGame], status_code=status.HTTP_200_OK)
def list_records():
    storage = get_storage()
    return storage.list_all()

@app.post("/records", response_model=BoardGame, status_code=status.HTTP_201_CREATED)
def create_record(payload: BoardGameCreate):
    storage = get_storage()
    created = storage.add(payload.model_dump())
    return created

@app.post("/records/from-text", response_model=BoardGame, status_code=status.HTTP_201_CREATED)
def create_from_text(payload: AIRequest):
    try:
        raw_proposal = AIService.get_proposal(payload.text)
    except AIProviderUnavailableError as e:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e))
    
    valid_data, error_reason = AIService.validate_and_build(raw_proposal)
    if error_reason or not valid_data:
        err_status = (
            "clarification_needed"
            if error_reason and "Clarification needed" in error_reason
            else "validation_failed"
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"status": err_status, "reason": error_reason}
        )

    storage = get_storage()
    created = storage.add(valid_data.model_dump())
    return created
