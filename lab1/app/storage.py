import json
import os
import uuid
import threading
from typing import List, Dict, Any

class JSONStorage:
    def __init__(self, file_path: str):
        self.file_path = file_path
        self._lock = threading.Lock()
        self._ensure_file()

    def _ensure_file(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.file_path)), exist_ok=True)
        if not os.path.exists(self.file_path):
            with open(self.file_path, "w", encoding="utf-8") as f:
                json.dump([], f)

    def list_all(self) -> List[Dict[str, Any]]:
        with self._lock:
            with open(self.file_path, "r", encoding="utf-8") as f:
                try:
                    return json.load(f)
                except json.JSONDecodeError:
                    return []

    def add(self, data: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            records = []
            if os.path.exists(self.file_path):
                with open(self.file_path, "r", encoding="utf-8") as f:
                    try:
                        records = json.load(f)
                    except json.JSONDecodeError:
                        records = []

            record = dict(data)
            record["id"] = str(uuid.uuid4())
            records.append(record)

            with open(self.file_path, "w", encoding="utf-8") as f:
                json.dump(records, f, ensure_ascii=False, indent=2)
            return record
