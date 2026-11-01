"""Завантаження моделей заздалегідь: `python -m campus_rag.download` (LECTURE_PRACTICE_GUIDE.md, крок 6).

Завантажує в кеш Hugging Face (HF_HOME) модель векторних представлень, модель повторного
ранжування і словник tiktoken, щоб перший запит практики не чекав на приховані завантаження.
Спершу читає .env: якщо там є HF_TOKEN, Hugging Face дає вищі ліміти й швидше завантаження.
Токен необов'язковий і ніде не друкується.
  --light   без моделі повторного ранжування (≈ 2,3 ГБ): полегшений режим, LECTURE_PRACTICE_GUIDE.md, розділ 0.6
"""

from __future__ import annotations

import argparse
import os
import time

from .config import EMBEDDING_MODEL, RERANKER_MODEL, load_env


def main() -> None:
    parser = argparse.ArgumentParser(description="Завантаження моделей лекційного коду «Кампус»")
    parser.add_argument("--light", action="store_true", help="без моделі повторного ранжування")
    args = parser.parse_args()
    env_file = load_env()
    light = args.light or os.getenv("CAMPUS_NO_RERANK") == "1"
    print(f".env: {env_file or 'не знайдено'}; HF_TOKEN: {'задано' if os.getenv('HF_TOKEN') else 'не задано (необов’язково)'}")
    print(f"Кеш моделей: {os.getenv('HF_HOME') or 'типовий кеш Hugging Face у профілі користувача'}")

    from sentence_transformers import CrossEncoder, SentenceTransformer   # важкий імпорт — лише тут

    start = time.perf_counter()
    model = SentenceTransformer(EMBEDDING_MODEL)
    get_dim = getattr(model, "get_embedding_dimension", None) or model.get_sentence_embedding_dimension
    print(f"OK {EMBEDDING_MODEL}: {get_dim()} вимірів, {time.perf_counter() - start:.0f} с")
    if light:
        print(f"Пропущено {RERANKER_MODEL}: полегшений режим (у .env має бути CAMPUS_NO_RERANK=1)")
    else:
        start = time.perf_counter()
        CrossEncoder(RERANKER_MODEL)
        print(f"OK {RERANKER_MODEL}: {time.perf_counter() - start:.0f} с")

    import tiktoken

    tiktoken.get_encoding("o200k_base")
    print("OK словник tiktoken o200k_base")
    print("Готово. Далі: python -m campus_rag.index")


if __name__ == "__main__":
    main()
