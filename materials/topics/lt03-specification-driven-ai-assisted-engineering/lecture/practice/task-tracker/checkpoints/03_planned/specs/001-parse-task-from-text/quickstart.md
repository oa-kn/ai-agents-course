# Quickstart: перевірка POST /tasks/parse

1. Тести без мережі й ключа:

   ```powershell
   uv run pytest
   ```

2. Ручна перевірка (потрібен ключ у `.env`):

   ```powershell
   uv run uvicorn app.main:app --reload
   ```

   У `http://127.0.0.1:8000/docs` надіслати `{"text": "Купити молоко"}` на `POST /tasks/parse` і переконатися, що задача є в `GET /tasks`.

3. Eval на 8 фразах:

   ```powershell
   uv run python evals/run_eval.py --provider openai --save
   ```
