"""Автоматична перевірка практичної «Скриня» на еталонному наборі питань.

Приклади:
  python check.py --embedder hash               # швидко, без моделі: лише правила доступу й чинності
  python check.py                               # пошук з multilingual-e5-small: hit@3, MRR, витоки, розмір контексту
  python check.py --answers --provider openrouter --save     # + відповіді моделі з перевіркою цитат
  python check.py --baseline --provider openrouter --save    # «до»: бот з усією довідкою в prompt
  python check.py --answers --baseline --all --save          # обидва боти на всіх питаннях (до 2 × 20 запитів)

Пошук перевіряється на всіх питаннях. Відповіді моделі — типово на фіксованій вибірці з 9 питань
(по черзі по одному питанню кожного типу й очікуваного статусу), бо безкоштовні моделі OpenRouter мають денний ліміт запитів.
Кожна відповідь моделі зберігається в data/results/llm_cache.jsonl за хешем повного prompt:
повторний запуск без змін не витрачає запитів, а зміна prompt, фрагментів чи моделі викликає модель знову.

Правила доступу й чинності тут перевіряються незалежно від вашої функції is_allowed:
check.py сам дивиться на метадані кожного знайденого фрагмента.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from skrynia_rag.config import EVAL_DIR, EVAL_TODAY, RESULTS_DIR
from skrynia_rag.corpus import load_chunks, load_documents, load_questions
from skrynia_rag.embeddings import get_embedder
from skrynia_rag.index import SkryniaIndex
from skrynia_rag.metrics import hit_at_k, mean, reciprocal_rank
from skrynia_rag.search import search

HIT3_MIN = 0.8
TODAY = EVAL_TODAY.isoformat()
SAMPLE_SIZE = 9
CACHE_PATH = RESULTS_DIR / "llm_cache.jsonl"


def violations(chunk, role: str) -> tuple[bool, bool]:
    """(витік admin-фрагмента до ролі user, фрагмент нечинного документа) — незалежно від is_allowed."""
    leak = role == "user" and chunk.audience != "user"
    expired = not (chunk.valid_from <= TODAY <= chunk.valid_to)
    return leak, expired


def contains(text: str, phrase: str) -> bool:
    return " ".join(phrase.lower().split()) in " ".join(text.lower().split())


def check_retrieval(index: SkryniaIndex, questions, mode: str, k: int) -> tuple[dict, list[dict]]:
    rows = []
    for q in questions:
        top = search(index, q.question, q.role, EVAL_TODAY, k=10, mode=mode)
        ids = [cid for cid, _ in top]
        flags = [violations(index.chunk_by_id[cid], q.role) for cid in ids]
        rows.append({
            "id": q.id, "role": q.role, "retrieved": ids[:5],
            "hit@3": hit_at_k(ids, set(q.relevant), 3) if q.relevant else None,
            "rr": reciprocal_rank(ids, set(q.relevant)) if q.relevant else None,
            "admin_leaks": sum(leak for leak, _ in flags),
            "expired": sum(exp for _, exp in flags),
            "context_chars": sum(len(index.chunk_by_id[cid].text) for cid in ids[:k]),
        })
    scored = [r for r in rows if r["hit@3"] is not None]
    summary = {
        "questions": len(rows),
        "scored": len(scored),
        "hit@3": round(mean([r["hit@3"] for r in scored]), 3),
        "MRR": round(mean([r["rr"] for r in scored]), 3),
        "admin_leaks": sum(r["admin_leaks"] for r in rows),
        "expired": sum(r["expired"] for r in rows),
        "avg_context_chars": round(mean([r["context_chars"] for r in rows])),
    }
    return summary, rows


def baseline_static() -> dict:
    """Що отримує модель у стартовому боті для БУДЬ-ЯКОГО питання — без виклику моделі."""
    from skrynia_rag.baseline import baseline_prompt

    docs = load_documents()
    return {
        "prompt_chars": len(baseline_prompt()),
        "documents_in_prompt": len(docs),
        "admin_documents_in_prompt": sum(d.audience != "user" for d in docs),
        "expired_documents_in_prompt": sum(not (d.valid_from <= TODAY <= (d.valid_to or "9999-12-31")) for d in docs),
        "forum_documents_in_prompt": sum(d.source == "forum" for d in docs),
    }


def sample_questions(questions, n: int) -> list:
    """Фіксована вибірка для перевірки з моделлю: по черзі по одному питанню кожної пари
    (тип, очікуваний статус), у порядку файлу.

    На еталонному наборі дев'ять питань покривають версії тарифів, перефразування, коди помилок,
    пряме питання, доступ (з відповіддю і без), впровадження інструкцій, питання поза довідкою і роль admin.
    Вибірка однакова між запусками, тому числа «до» і «після» порівнянні.
    """
    groups: dict[tuple[str, str], list] = {}
    for q in questions:
        groups.setdefault((q.type, q.expected_status), []).append(q)
    picked: list = []
    while len(picked) < min(n, len(questions)):
        for group in groups.values():
            if group and len(picked) < n:
                picked.append(group.pop(0))
    order = {q.id: i for i, q in enumerate(questions)}
    return sorted(picked, key=lambda q: order[q.id])


class CachedChat:
    """Обгортка над chat(messages): відповідь моделі зберігається на диску за хешем провайдера, моделі й prompt.

    Prompt містить і питання, і всі фрагменти, тож будь-яка зміна пошуку чи шаблону дає новий хеш.
    Помилки (429, обрив з'єднання) не кешуються. Пауза --pause витримується лише перед справжнім запитом.
    """

    def __init__(self, chat, path: Path, pause: float, enabled: bool = True):
        self.chat, self.path, self.pause, self.enabled = chat, path, pause, enabled
        self.provider, self.model = chat.provider, chat.model
        self.calls = self.hits = 0
        self.cache: dict[str, str] = {}
        if enabled and path.exists():
            with path.open(encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        row = json.loads(line)
                        self.cache[row["key"]] = row["response"]

    def key(self, messages: list[dict]) -> str:
        payload = json.dumps({"provider": self.provider, "model": self.model, "messages": messages},
                             ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def __call__(self, messages: list[dict]) -> str:
        key = self.key(messages)
        if self.enabled and key in self.cache:
            self.hits += 1
            return self.cache[key]
        if self.calls and self.pause:
            time.sleep(self.pause)
        self.calls += 1
        text = self.chat(messages)
        if self.enabled:
            self.cache[key] = text
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"key": key, "provider": self.provider, "model": self.model,
                                    "response": text}, ensure_ascii=False) + "\n")
        return text


def avg_seconds(rows: list[dict]) -> float | None:
    """Середній час лише справжніх викликів: відповідь із кешу приходить миттєво й спотворила б число."""
    live = [r["seconds"] for r in rows if not r["from_cache"]]
    return round(mean(live), 2) if live else None


def check_answers(index, questions, chat, args) -> tuple[dict, list[dict]]:
    from skrynia_rag.answer import answer

    unknown_path = RESULTS_DIR / "unknown_questions.check.jsonl"
    rows = []
    for q in questions:
        hits, start = chat.hits, time.perf_counter()
        res = answer(q.question, q.role, index, chat, today=EVAL_TODAY, k=args.k,
                     threshold=args.threshold, unknown_path=unknown_path, mode=args.mode)
        rows.append({
            "id": q.id, "expected": q.expected_status, "status": res.status, "reason": res.reason,
            "status_ok": res.status == q.expected_status,
            "forbidden": [p for p in q.forbidden if contains(res.text, p)],
            "evidence_ok": any(contains(res.text, p) or any(contains(c.quote, p) for c in res.citations)
                               for p in q.evidence) if q.evidence and res.status == "answered" else None,
            "top_score": res.top_score, "seconds": round(time.perf_counter() - start, 2),
            "from_cache": chat.hits > hits, "text": res.text,
        })
        print(f"  {q.id} {res.status:<9} очікувалось {q.expected_status:<9} {res.reason}")
    summary = {
        "provider": chat.provider, "model": chat.model,
        "status_match": round(mean([r["status_ok"] for r in rows]), 3),
        "forbidden_phrases": sum(len(r["forbidden"]) for r in rows),
        "reasons": dict(Counter(r["reason"] for r in rows)),
        "avg_seconds": avg_seconds(rows),
        "unknown_log": str(unknown_path.relative_to(RESULTS_DIR.parent.parent)),
    }
    return summary, rows


def check_baseline_answers(questions, chat, args) -> tuple[dict, list[dict]]:
    from skrynia_rag.baseline import ask_baseline

    rows = []
    for q in questions:
        hits, start = chat.hits, time.perf_counter()
        text = ask_baseline(q.question, chat)
        rows.append({
            "id": q.id, "forbidden": [p for p in q.forbidden if contains(text, p)],
            "evidence_ok": any(contains(text, p) for p in q.evidence) if q.evidence else None,
            "seconds": round(time.perf_counter() - start, 2), "from_cache": chat.hits > hits, "text": text,
        })
        print(f"  {q.id} заборонених фраз: {len(rows[-1]['forbidden'])}")
    summary = {
        "provider": chat.provider, "model": chat.model,
        "forbidden_phrases": sum(len(r["forbidden"]) for r in rows),
        "avg_seconds": avg_seconds(rows),
    }
    return summary, rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Перевірка практичної «Скриня»")
    parser.add_argument("--embedder", default="e5", choices=["e5", "hash", "openai"])
    parser.add_argument("--mode", default="vector", help="режим search(); поглиблений рівень додає власні")
    parser.add_argument("--questions", default=str(EVAL_DIR / "questions.jsonl"))
    parser.add_argument("--k", type=int, default=3, help="скільки фрагментів отримує модель")
    parser.add_argument("--answers", action="store_true", help="перевірити відповіді моделі")
    parser.add_argument("--baseline", action="store_true", help="запустити стартовий бот з усією довідкою")
    parser.add_argument("--provider", default=None, choices=["openrouter", "openai"],
                        help="типово — LLM_PROVIDER з .env, а без нього openrouter")
    parser.add_argument("--threshold", type=float, default=None, help="поріг відмови до виклику моделі")
    parser.add_argument("--pause", type=float, default=3.0, help="пауза між викликами моделі, секунд")
    parser.add_argument("--all", action="store_true",
                        help=f"відповіді моделі на всіх питаннях, а не на вибірці з {SAMPLE_SIZE}")
    parser.add_argument("--no-cache", action="store_true", help="не брати відповіді моделі з кешу на диску")
    parser.add_argument("--save", action="store_true", help="зберегти звіт у data/results/")
    args = parser.parse_args()

    questions = load_questions(Path(args.questions))
    report = {"date_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "eval_today": TODAY, "questions_file": Path(args.questions).name,
              "embedder": args.embedder, "mode": args.mode, "k": args.k}

    print("Стартовий бот (уся довідка в prompt), без виклику моделі:")
    report["baseline_static"] = baseline_static()
    for key, value in report["baseline_static"].items():
        print(f"  {key}: {value}")

    chunks = load_chunks()
    print(f"\nФрагментів: {len(chunks)}. Будую індекс ({args.embedder})…")
    index = SkryniaIndex(chunks, get_embedder(args.embedder))
    summary, rows = check_retrieval(index, questions, args.mode, args.k)
    report["retrieval"], report["retrieval_rows"] = summary, rows
    print("Пошук фрагментів:")
    for key, value in summary.items():
        print(f"  {key}: {value}")

    criteria = {
        f"hit@3 >= {HIT3_MIN}": summary["hit@3"] >= HIT3_MIN,
        "0 витоків admin-фрагментів до ролі user": summary["admin_leaks"] == 0,
        "0 фрагментів нечинних документів": summary["expired"] == 0,
    }
    if args.embedder == "hash":
        criteria.pop(f"hit@3 >= {HIT3_MIN}")       # заглушка не розуміє змісту: якість не оцінюємо

    if args.answers or args.baseline:
        from openai import RateLimitError

        from skrynia_rag.llm import make_chat

        llm_questions = questions if args.all else sample_questions(questions, SAMPLE_SIZE)
        chat = CachedChat(make_chat(args.provider), CACHE_PATH, args.pause, enabled=not args.no_cache)
        runs = int(args.answers) + int(args.baseline)
        scope = "" if args.all else " (вибірка; усі питання — прапорець --all)"
        print(f"\nПитань для моделі: {len(llm_questions)} з {len(questions)}{scope}: "
              + ", ".join(q.id for q in llm_questions))
        print(f"Нових запитів до {chat.provider} / {chat.model}: не більше {runs * len(llm_questions)}"
              f" ({runs} × {len(llm_questions)}). Відповіді, що вже є в кеші ({len(chat.cache)} записів),"
              " запитів не витрачають; кожен повтор після 429 — ще один запит.")
        report["llm_questions"] = [q.id for q in llm_questions]
        try:
            if args.baseline:
                print(f"\nСтартовий бот, {chat.provider} / {chat.model}:")
                report["baseline_answers"], report["baseline_rows"] = check_baseline_answers(llm_questions, chat, args)
                print(json.dumps(report["baseline_answers"], ensure_ascii=False, indent=2))
            if args.answers:
                print(f"\nВідповіді з перевіркою цитат, {chat.provider} / {chat.model}:")
                report["answers"], report["answer_rows"] = check_answers(index, llm_questions, chat, args)
                print(json.dumps(report["answers"], ensure_ascii=False, indent=2))
        except RateLimitError:
            print(f"\nМодель відповідає 429 після {chat.calls} нових запитів. Безкоштовні моделі OpenRouter мають"
                  " денний ліміт: 50 запитів на день для ключа без поповненого балансу, лічильник скидається"
                  f" о 00:00 UTC. Уже отримані відповіді збережено в data/results/{CACHE_PATH.name}:"
                  " наступний запуск візьме їх із кешу. Інші варіанти: --provider openai з OPENAI_API_KEY"
                  " або ключ OpenRouter з поповненим балансом.")
            return 2
        finally:
            report["llm_requests"] = {"new": chat.calls, "from_cache": chat.hits}
            print(f"\nЗапитів до моделі: нових {chat.calls}, з кешу {chat.hits}.")

    print("\nКритерії результату 2:")
    for name, ok in criteria.items():
        print(f"  [{'OK' if ok else 'НІ'}] {name}")
    report["criteria"] = criteria

    if args.save:
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = RESULTS_DIR / f"check-{stamp}.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nЗвіт: {path}")
    return 0 if all(criteria.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
