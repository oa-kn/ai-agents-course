import os

STORAGE_PATH = os.getenv("STORAGE_PATH", "lab1/data/storage.json")
AI_PROVIDER = os.getenv("AI_PROVIDER", "mock")  # mock | live
MOCK_SCENARIO = os.getenv("MOCK_SCENARIO", "valid")  # valid | invalid_structure | invalid_semantics | incomplete | error
