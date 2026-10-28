"""Стартова точка — бот, що кладе всю довідку «Скрині» в один системний prompt.

Підхід і структуру prompt (роль → увесь контекст → правила) адаптовано з
ed-donner/agents, 1_foundations/twin/context.py, commit da893370 (MIT License, Copyright (c) 2025 Ed Donner,
https://github.com/ed-donner/agents). Там «цифровий двійник» отримує резюме й профіль людини повністю;
тут бот підтримки отримує повністю всі документи довідки, включно зі скасованими тарифами,
внутрішнім регламентом і сторінкою форуму. Цей файл не змінюйте: з ним порівнюється ваше рішення.
"""

from __future__ import annotations

from .config import DOCS_DIR
from .corpus import load_documents
from .llm import Chat

BASELINE_SYSTEM_PROMPT = """# Твоя роль

Ти — асистент підтримки хмарного сховища «Скриня». Ти відповідаєш користувачам на питання
про тарифи, синхронізацію, спільний доступ, відновлення файлів і помилки.

# Контекст

Ось уся довідка «Скрині», щоб ти міг відповідати на питання:

{knowledge}

# Правила

Відповідай українською, коротко й дружньо.
Відповідай лише на питання про «Скриню».
Якщо не знаєш відповіді, скажи, що не знаєш. Ніколи не вигадуй відповідь."""


def baseline_prompt(docs_dir=DOCS_DIR) -> str:
    knowledge = "\n\n".join(f"# {doc.title}\n\n{doc.plain_text()}" for doc in load_documents(docs_dir))
    return BASELINE_SYSTEM_PROMPT.format(knowledge=knowledge)


def ask_baseline(question: str, chat: Chat) -> str:
    messages = [{"role": "system", "content": baseline_prompt()},
                {"role": "user", "content": question}]
    return chat(messages)
