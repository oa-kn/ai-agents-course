"""Лекційна практика «Кампус» без зошитів: кожен крок — команда застосунку.

    python -m campus_rag.practice --list            перелік блоків і кроків
    python -m campus_rag.practice p2                усі кроки блоку П2 теми 4 (лише офлайн-частини)
    python -m campus_rag.practice p2.metrics        один крок
    python -m campus_rag.practice p5.1 --live       тема 5, блок П1, разом із викликами моделі
    python -m campus_rag.practice p6.2              тема 6, кроки p6.2 (межі агента), лише офлайн-частини

Прапорці:
  --live       дозволити виклики моделі генерації (потрібен ключ у .env; кожен крок пише, скільки викликів)
  --no-rerank  полегшений режим без моделі повторного ранжування (те саме, що CAMPUS_NO_RERANK=1)
  --hash       заглушки замість моделей: перевірити, що кроки запускаються, без завантажень

Блоки p1–p4 — лекційна практика теми 4 (її LECTURE_PRACTICE_GUIDE.md); блоки p5.1–p5.3 — лекційна
практика теми 5 «Tools, MCP та інтеграція AI із зовнішніми системами», кроки — у practice_tools.py;
блоки p6.1–p6.2 — лекційна практика теми 6 «AI Agents та Agentic Workflows», кроки — у practice_agent.py.
Кроки лише викликають функції пакета `campus_rag`: та сама логіка працює в сервісі `/ask`, тестах
і оцінюванні. Наступні теми курсу розширюють цей самий застосунок, додаючи свої кроки в реєстр STEPS.
"""

from __future__ import annotations

import argparse
import dataclasses
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Callable

from .config import DOCS_DIR, EVAL_TODAY, load_env
from .console import heading, show                # спільні з кроками теми 5 (practice_tools.py)
from .practice_agent import BLOCKS as BLOCKS6, STEPS as STEPS6
from .practice_tools import BLOCKS as BLOCKS5, STEPS as STEPS5

load_env()                         # спершу .env: CAMPUS_NO_RERANK і NO_ANSWER_THRESHOLD читаються під час імпорту

TODAY = EVAL_TODAY                 # фіксована дата еталону: результати не залежать від календаря
QUESTION = "Коли подати остаточний примірник роботи на кафедру?"
PHRASES = [
    "Як перевірити підпис?",
    "Чи дійсний мій КЕП?",
    "Не можу перевірити підпис",
    "Коли подати роботу на кафедру?",
    "Крайній строк здачі диплома",
    "Редагувати після підпису дозволено",
    "Редагувати після підпису не дозволено",
    "Підпис у форматі PAdES",
]
BETS = ["як перевірити підпис", "PAdES", "чи можна редагувати файл після підпису", "коли подати роботу на кафедру"]
RECORDS_Q = "Куди заносять тему й оцінку роботи?"


# --- спільний стан кроків ---------------------------------------------------------------

@dataclass
class Ctx:
    """Те, що потрібно кількома крокам: моделі, індекс і сервіс створюються лише раз і лише коли треба."""

    live: bool = False
    rerank_enabled: bool = True
    hash: bool = False
    chat: Callable[[list[dict]], str] | None = None      # тести підставляють заглушку
    tool_llm: Callable | None = None                     # тема 5: заглушка виклику моделі з tools
    calls: list[str] = field(default_factory=list)

    @cached_property
    def embedder(self):
        from .embeddings import get_embedder
        return get_embedder("hash" if self.hash else "e5")

    @cached_property
    def chunks(self):
        from .corpus import load_chunks
        return load_chunks("headings")

    @cached_property
    def index(self):
        from .index import CampusIndex
        return CampusIndex(self.chunks, self.embedder, path=None)     # індекс у пам'яті: data/qdrant вільна

    @property
    def chunk_by_id(self) -> dict:
        return self.index.chunk_by_id

    @cached_property
    def reranker(self):
        if not self.rerank_enabled:
            return None
        from .rerank import KeywordOverlapReranker, Reranker
        return KeywordOverlapReranker() if self.hash else Reranker()

    @cached_property
    def rag(self):
        from .service import CampusRAG
        return CampusRAG(self.index, self.reranker, chat=self.chat_fn)

    def chat_fn(self, messages: list[dict]) -> str:
        """Один виклик моделі генерації; лічильник показує, скільки викликів зробив крок."""
        self.calls.append("chat")
        if self.chat is not None:
            return self.chat(messages)
        from .llm import chat
        return chat(messages).text

    @cached_property
    def rules(self):
        """Тема 5: та сама предметна функція пошуку правил, що й у сервері MCP."""
        from .rules import RulesSearch
        return RulesSearch(self.index, self.reranker, TODAY)

    def tool_turn(self, messages: list[dict], tools: list[dict], tool_choice="auto"):
        """Тема 5: один виклик моделі з описами інструментів; функції тут не виконуються."""
        self.calls.append("tools")
        if self.tool_llm is not None:
            return self.tool_llm(messages, tools, tool_choice)
        from .llm import chat_tools
        return chat_tools(messages, tools, tool_choice)

    def can_call_model(self) -> bool:
        if not self.live:
            print("(виклики моделі вимкнено: додайте --live, щоб запустити цю частину)")
            return False
        if self.chat is not None or self.tool_llm is not None:
            return True
        from .llm import has_key
        if not has_key():
            print("(ключа моделі генерації немає: див. SETUP.md, крок 5; офлайн-частини працюють і без нього)")
            return False
        return True

    def close(self) -> None:
        if "index" in self.__dict__:
            self.index.close()


# --- П1. Контекст і векторні представлення ----------------------------------------------

def p1_context(ctx: Ctx) -> None:
    """v0–v2: три версії одного виклику, кількість token і (з --live) відповіді моделі."""
    from .context import context_versions, count_tokens
    from .llm import model_name

    versions = context_versions(QUESTION)
    heading("Три версії контексту: token (оцінка словником o200k_base)")
    show([{"версія": name, "token": count_tokens(m)} for name, m in versions.items()])
    if not ctx.can_call_model():
        return
    import time
    heading(f"Відповіді моделі {model_name()} — 3 виклики")
    rows = []
    for name, messages in versions.items():
        start = time.perf_counter()
        text = ctx.chat_fn(messages)
        rows.append({"версія": name, "секунд": round(time.perf_counter() - start, 1), "відповідь": text[:200]})
    show(rows)


def p1_cost(ctx: Ctx) -> None:
    """Орієнтовна ціна вхідних token за приклад ціни — для порівняння версій між собою."""
    from .context import context_versions, count_tokens

    price_per_million = 0.40          # приклад, $; замініть ціною з прайсу вашого провайдера
    rows = []
    for name, messages in context_versions(QUESTION).items():
        tokens = count_tokens(messages)
        rows.append({"версія": name, "token": tokens,
                     "$ за виклик": tokens * price_per_million / 1e6,
                     "$ за 10 000 питань": tokens * price_per_million / 1e6 * 10_000})
    show(rows, digits=5)


def has_eight_calendar_days(answer: str) -> bool:
    """Лексична ознака потрібного строку, а не перевірка всієї відповіді за змістом."""
    text = " ".join(answer.lower().replace("*", "").replace("_", "").split())
    pattern = r"(?<!\w)(?:8|вісім|восьми)\s+календарн(?:і|их)\s+дн(?:і|ів)(?!\w)"
    for match in re.finditer(pattern, text):
        if not re.search(r"\bне\s*$", text[:match.start()]):
            return True
    return False


def p1_needle(ctx: Ctx) -> None:
    """«Голка в копиці»: той самий факт на початку, в середині й у кінці довгого контексту (15 викликів)."""
    from .context import build_messages, count_tokens, haystack

    if not ctx.can_call_model():
        return
    repeats = 5
    rows = []
    for position in ["start", "middle", "end"]:
        messages = build_messages(QUESTION, haystack(position))
        hits = sum(has_eight_calendar_days(ctx.chat_fn(messages)) for _ in range(repeats))
        rows.append({"позиція": position, "token": count_tokens(messages), "збігів строку": f"{hits} / {repeats}"})
    show(rows)


def p1_bow(ctx: Ctx) -> None:
    """Мішок слів: схожість за спільними словами помиляється в обидва боки."""
    from .text import bag_of_words, cosine

    def pair(a: str, b: str) -> float:
        va, vb = bag_of_words([a, b])
        return cosine(va, vb)

    show([{"пара": "перевірити підпис / дійсний КЕП", "мішок слів": pair(PHRASES[0], PHRASES[1])},
          {"пара": "дозволено / не дозволено", "мішок слів": pair(PHRASES[5], PHRASES[6])}])


def p1_meanings(ctx: Ctx) -> None:
    """Карта сенсів: косинусна схожість усіх восьми фраз моделлю векторних представлень."""
    import numpy as np

    e = ctx.embedder
    print(f"Модель: {e.name}; вимірів: {e.dim}")
    V = np.array([e.embed_query(p) for p in PHRASES])
    S = V @ V.T                                         # вектори нормалізовані: скалярний добуток = косинус
    short = [p[:14] for p in PHRASES]
    show([{"фраза": short[i], **{str(j + 1): float(S[i, j]) for j in range(len(PHRASES))}}
          for i in range(len(PHRASES))], digits=2)
    print("Стовпці 1–8 — ті самі фрази в тому самому порядку.")
    texts = ["Роботу подають на кафедру не пізніше ніж за 8 календарних днів до засідання.",
             "Підпис перевіряють за посиланням czo.gov.ua/verify."]
    P = e.embed_passages(texts)
    q = e.embed_query("Який крайній строк здачі диплома?")
    scores = P @ q
    heading("Два фрагменти → матриця → запит → порядок кандидатів")
    print("Форма матриці і запиту:", P.shape, q.shape)
    show([{"фрагмент": t, "оцінка": float(s)} for t, s in zip(texts, scores)])


def p1_nearest(ctx: Ctx) -> None:
    """Прогноз: які дві фрази найближчі до запиту без спільних слів?"""
    query = "Що робити, якщо після підпису знайшов помилку?"
    candidates = ["Як перевірити підпис?", "Підпис у форматі PAdES",
                  "Коли подати роботу на кафедру?", "Чи можна змінити підписаний файл?"]
    q = ctx.embedder.embed_query(query)
    rows = [{"фраза": c, "схожість": float(ctx.embedder.embed_query(c) @ q)} for c in candidates]
    print("Запит:", query)
    show(sorted(rows, key=lambda r: -r["схожість"]))


def p1_limits(ctx: Ctx) -> None:
    """Три межі векторної схожості: заперечення, відсутні префікси, несумісні моделі; ліміт входу."""
    import numpy as np

    from .corpus import load_questions
    from .embeddings import E5Embedder, HashEmbedder
    from .eval import evaluate_retrieval
    from .index import CampusIndex

    e = ctx.embedder

    def sim(a: str, b: str) -> float:
        return float(e.embed_query(a) @ e.embed_query(b))

    heading("Заперечення")
    show([{"пара": "дозволено / не дозволено", "схожість": sim(PHRASES[5], PHRASES[6])},
          {"пара": "перевірити підпис / не можу перевірити підпис", "схожість": sim(PHRASES[0], PHRASES[2])}])

    heading("Префікси query: / passage: — пошук v0 на еталонному наборі")
    rows = []
    for use_prefixes in (True, False):
        emb = e if (use_prefixes or ctx.hash) else E5Embedder(use_prefixes=False)
        idx = CampusIndex(ctx.chunks, emb, path=None)
        r = evaluate_retrieval(idx, load_questions(), ["v0"], TODAY)["v0"]
        rows.append({"префікси": use_prefixes, "hit@3": r["hit@3"], "MRR@3": r["MRR"]})
        idx.close()
    show(rows)

    heading("Несумісні моделі: документи однією моделлю, запит — іншою")
    P = e.embed_passages([c.text for c in ctx.chunks])
    for name, qv in [("та сама модель", e.embed_query(QUESTION)),
                     ("інша модель", HashEmbedder().embed_query(QUESTION))]:
        best = np.argsort(P @ qv)[::-1][:3]
        print(f"{name:<15} →", [ctx.chunks[i].chunk_id for i in best])

    if ctx.hash:
        return
    heading("Ліміт входу моделі векторних представлень")
    tok = e.model.tokenizer
    passage = "passage: " + "Службова примітка. " * 600 + "Строк подання роботи — 8 календарних днів до засідання."
    full = tok(passage, truncation=False)["input_ids"]
    used = tok(passage, truncation=True, max_length=e.model.max_seq_length)["input_ids"]
    print("До обрізання / вхід моделі / ліміт:", len(full), len(used), e.model.max_seq_length)
    print("Кінець фактичного входу:", tok.decode(used[-20:]))


# --- П2. Пошук, вимірювання і життєвий цикл індексу -------------------------------------

def p2_bets(ctx: Ctx) -> None:
    """Ctrl+F проти бібліотекаря: BM25 (v1) і перебір векторів (v0) на чотирьох запитах."""
    from .index import build_inverted_index

    inv = build_inverted_index(ctx.chunks)
    print("index['pades'] =", sorted(inv["pades"]))
    show([{"запит": q,
           "BM25 (v1)": ", ".join(cid for cid, _ in ctx.index.bm25_search(q, k=3)),
           "вектори (v0)": ", ".join(cid for cid, _ in ctx.index.numpy_search(q, k=3))} for q in BETS])


def p2_filters(ctx: Ctx) -> None:
    """Фільтр після top-3 проти фільтра до ранжування; правило доступу на всіх питаннях."""
    from .corpus import load_questions
    from .index import is_allowed
    from .search import search

    q = "Що кафедра перевіряє в остаточному PDF?"
    top3 = [cid for cid, _ in ctx.index.numpy_search(q, k=3)]
    show([{"спосіб": "без фільтра", "top-3": ", ".join(top3)},
          {"спосіб": "фільтр ПІСЛЯ top-3",
           "top-3": ", ".join(c for c in top3 if is_allowed(ctx.chunk_by_id[c], "student", TODAY))},
          {"спосіб": "фільтр ДО ранжування",
           "top-3": ", ".join(cid for cid, _ in ctx.index.vector_search(q, "student", TODAY, k=3))}])
    for version in ["v2", "v3"]:
        for qq in load_questions():
            ids = [cid for cid, _ in search(ctx.index, qq.text, "student", TODAY, k=20, version=version)]
            assert not any(ctx.chunk_by_id[c].access == "staff" for c in ids), (version, qq.id)
    print("Перевірка: жоден фрагмент staff не потрапив до студента у v2 і v3 на жодному питанні.")


def p2_hybrid(ctx: Ctx) -> None:
    """Злиття рангів RRF на іграшковому прикладі і гібридний пошук v3 на запитах-ставках."""
    from .index import rrf

    show([{"документ": d, "RRF": s} for d, s in rrf(["PAdES", "FAQ", "положення"],
                                                     ["FAQ", "положення", "PAdES"])], digits=5)
    show([{"запит": q, "гібрид v3 (student)":
           ", ".join(cid for cid, _ in ctx.index.hybrid_search(q, "student", TODAY, k=3))} for q in BETS])


def p2_rerank(ctx: Ctx) -> None:
    """Порядок кандидатів до і після повторного ранжування."""
    from .rerank import rerank

    if ctx.reranker is None:
        print("(полегшений режим: повторне ранжування вимкнено)")
        return
    q = "чи можна редагувати файл після підпису"
    candidates = [cid for cid, _ in ctx.index.hybrid_search(q, "student", TODAY, k=20)]
    print("Запит:", q)
    print("до повторного ранжування:", candidates[:3])
    show([{"оцінка": s, "фрагмент": cid}
          for cid, s in rerank(ctx.reranker, q, candidates, ctx.chunk_by_id, top=3)], digits=4)


def p2_metrics(ctx: Ctx) -> None:
    """Таблиця метрик v0–v4 на еталонному наборі і розріз за типами питань."""
    from .corpus import load_questions
    from .eval import evaluate_retrieval

    versions = ["v0", "v1", "v2", "v3"] + (["v4"] if ctx.reranker else [])
    report = evaluate_retrieval(ctx.index, load_questions(), versions, TODAY, reranker=ctx.reranker)
    show([{"версія": v, "пошук": r["name"], "питань": r["scored_questions"], "hit@3": r["hit@3"],
           "MRR@3": r["MRR"], "MAP@3": r["MAP"], "витоки": r["leaks"]} for v, r in report.items()])
    types = sorted({t for r in report.values() for t in r["by_type"]})
    heading("hit@3 за типами питань")
    show([{"версія": v, **{t: r["by_type"].get(t, 0.0) for t in types}} for v, r in report.items()], digits=2)


def p2_chunking(ctx: Ctx) -> None:
    """Контрольований дослід поділу: A fixed, B fixed-enriched, C headings — на тих самих питаннях."""
    from .corpus import load_chunks, load_questions
    from .eval import evaluate_retrieval
    from .index import CampusIndex

    questions = load_questions()
    rows, reports = [], {}
    for name, strategy in [("A fixed", "fixed"), ("B fixed-enriched", "fixed-enriched")]:
        idx = CampusIndex(load_chunks(strategy), ctx.embedder, path=None)
        reports[name] = evaluate_retrieval(idx, questions, ["v2", "v3"], TODAY, chunking=strategy)
        idx.close()
    c = evaluate_retrieval(ctx.index, questions, ["v2", "v3"], TODAY)
    same = {r["id"] for r in reports["B fixed-enriched"]["v2"]["questions"] if "hit" in r}
    for name, rep in [*reports.items(), ("C headings", c)]:
        for v, r in rep.items():
            rows.append({"конфігурація": name, "версія": v, "питань": r["scored_questions"],
                         "hit@3": r["hit@3"], "MRR@3": r["MRR"]})
    for v in ["v2", "v3"]:
        sub = [r for r in c[v]["questions"] if r["id"] in same]
        rows.append({"конфігурація": "C, ті самі питання", "версія": v, "питань": len(sub),
                     "hit@3": sum(r["hit"] for r in sub) / len(sub), "MRR@3": sum(r["rr"] for r in sub) / len(sub)})
    show(rows)
    dropped = sorted({r["id"] for r in c["v2"]["questions"] if "hit" in r} - same)
    print("Питання, що випали зі знаменника A і B (відповідь розрізана межею фрагмента):", dropped)


def _without_section(doc, anchor: str):
    body = re.sub(rf"^## [^\n]*\{{#{anchor}\}}\s*\n.*?(?=^## |\Z)", "", doc.body, flags=re.M | re.S)
    return dataclasses.replace(doc, body=body)


def _top3(idx, query: str) -> dict[str, str]:
    return {name: ", ".join(cid for cid, _ in f(query, "student", TODAY, k=3))
            for name, f in [("вектори", idx.vector_search), ("BM25", idx.bm25_search_filtered),
                            ("гібрид", idx.hybrid_search)]}


def p2_lifecycle(ctx: Ctx) -> None:
    """Життєвий цикл індексу: порядкові номери, стабільні ID, sync_document, два індекси, доступ, модель."""
    from qdrant_client import QdrantClient
    from qdrant_client.models import Distance, PointStruct, VectorParams

    from .corpus import parse_document, split_by_headings
    from .embeddings import HashEmbedder
    from .index import CampusIndex, check_index_model, content_hash, point_id

    e, chunks = ctx.embedder, ctx.chunks
    reg_v2 = parse_document(DOCS_DIR / "thesis-regulation-v2.md")          # копія документа в пам'яті

    heading("Проблема 1. Порядкові номери замість стабільних ID")
    raw = QdrantClient(":memory:")
    raw.create_collection("naive", vectors_config=VectorParams(size=e.dim, distance=Distance.COSINE))

    def naive_load(chs):
        vecs = e.embed_passages([c.text for c in chs])
        raw.upsert("naive", points=[PointStruct(id=i, vector=v.tolist(), payload={"chunk_id": c.chunk_id})
                                    for i, (c, v) in enumerate(zip(chs, vecs))])

    def owner(i: int) -> str:
        return raw.retrieve("naive", [i])[0].payload["chunk_id"]

    naive_load(chunks)
    before = {i: owner(i) for i in [0, 1, len(chunks) - 1]}
    first_doc = chunks[0].doc_id
    naive_load([c for c in chunks if c.doc_id != first_doc])
    show([{"точка": i, "до": before[i], "після": owner(i)} for i in before])
    print("Точок у колекції:", raw.count("naive").count,
          "| фрагментів у корпусі тепер:", sum(c.doc_id != first_doc for c in chunks))
    raw.close()
    print("point_id стабільний:", point_id("thesis-regulation-v2#submission") == point_id("thesis-regulation-v2#submission"),
          "| інший фрагмент — інший UUID:", point_id("thesis-regulation-v2#submission") != point_id("thesis-regulation-v1#submission"))

    heading("Проблема 2. Нова редакція документа через sync_document")
    demo = CampusIndex(chunks, e, path=None)
    n0 = demo.count()
    print("Повторне завантаження:", demo.sync_document("thesis-regulation-v2", split_by_headings(reg_v2)),
          "| точок:", n0, "→", demo.count())
    edited = _without_section(reg_v2, "records")
    edited = dataclasses.replace(edited, body=edited.body.replace(
        "## Остаточне подання на кафедру {#submission}\n", "## Остаточне подання на кафедру {#submission}\n\nПримірник можна подати й через електронний кабінет.\n"))
    print("Нова редакція:", demo.sync_document("thesis-regulation-v2", split_by_headings(edited)), "| точок:", demo.count())
    show([{"після sync_document": k, "top-3": v} for k, v in _top3(demo, RECORDS_Q).items()])

    heading("Проблема 3 (запланований збій). Оновили лише Qdrant, BM25 — ні")
    broken = CampusIndex(chunks, e, path=None)
    broken.client.delete(broken.collection, points_selector=[point_id("thesis-regulation-v2#records")])
    show([{"оновили лише Qdrant": k, "top-3": v} for k, v in _top3(broken, RECORDS_Q).items()])
    broken.sync_document("thesis-regulation-v2", split_by_headings(_without_section(reg_v2, "records")))
    show([{"після sync_document": k, "top-3": v} for k, v in _top3(broken, RECORDS_Q).items()])
    broken.close()

    heading("Зміна доступу без зміни тексту")
    staff_only = split_by_headings(dataclasses.replace(reg_v2, access="staff"))
    print("Відбиток змінився:", content_hash(staff_only[0]) != content_hash(split_by_headings(reg_v2)[0]))
    print(demo.sync_document("thesis-regulation-v2", staff_only))
    show([{"положення стало staff": k, "top-3": v} for k, v in _top3(demo, QUESTION).items()])
    demo.close()

    heading("Проблема 4. Індекс, побудований іншою моделлю")
    with tempfile.TemporaryDirectory() as tmp:
        built = CampusIndex(chunks[:3], e, path=Path(tmp) / "qdrant")
        built.close()
        other = HashEmbedder() if not ctx.hash else type("Other", (), {"name": "інша-модель"})()
        try:
            check_index_model(Path(tmp) / "qdrant" / "campus_meta.json", other)
        except RuntimeError as err:
            print("Зупинено:", err)
        else:
            print("Моделі збігаються — індекс можна використовувати")


def p2_parent_child(ctx: Ctx) -> None:
    """Поділ «батько — дитина» проти гібриду v3 на розділах: hit@3, MRR@3 і token у контексті."""
    from .context import build_messages, count_tokens
    from .corpus import load_chunks, load_questions
    from .index import CampusIndex
    from .metrics import hit_at_k, mean, reciprocal_rank
    from .search import parent_child_search

    children = load_chunks("paragraphs")
    child_index = CampusIndex(children, ctx.embedder, path=None)
    print("Абзаців:", len(children), "| розділів:", len(ctx.chunks))
    scored = [q for q in load_questions() if q.relevant]
    runs = [("v3 гібрид, розділи",
             lambda q: [c for c, _ in ctx.index.hybrid_search(q.text, q.role, TODAY, k=20)[:3]]),
            ("батько — дитина",
             lambda q: [c for c, _ in parent_child_search(child_index, q.text, q.role, TODAY, top=3)])]
    rows = []
    for name, run in runs:
        ranked = {q.id: run(q) for q in scored}
        tokens = [count_tokens(build_messages(q.text, [ctx.chunk_by_id[c].text for c in ranked[q.id]]))
                  for q in scored]
        rows.append({"спосіб": name, "питань": len(scored),
                     "hit@3": mean([hit_at_k(ranked[q.id], set(q.relevant), 3) for q in scored]),
                     "MRR@3": mean([reciprocal_rank(ranked[q.id], set(q.relevant), 3) for q in scored]),
                     "token у контексті": mean(tokens)})
    show(rows)
    child_index.close()


# --- П3. RAG із перевіркою цитат і три збої ----------------------------------------------

RAG_QUESTIONS = ["Коли подати остаточний примірник роботи на кафедру?", "Який максимальний обсяг кваліфікаційної роботи у сторінках?", "Чи можна мати в магістерській роботі 50% збігів?"]


def p3_naive(ctx: Ctx) -> None:
    """v5: шаблон prompt і вільний текст відповіді (3 виклики)."""
    from .rag import PROMPT

    print(PROMPT)
    if not ctx.can_call_model():
        return
    for q in RAG_QUESTIONS:
        print(f"\n❓ {q}\n→ {ctx.rag.answer(q, 'student', TODAY, version='v5')}")


def p3_grounded(ctx: Ctx) -> None:
    """v6: відповідь за схемою, цитати перевіряє код (3 виклики)."""
    if not ctx.can_call_model():
        return
    rows = []
    for q in RAG_QUESTIONS:
        r = ctx.rag.answer(q, "student", TODAY, version="v6")
        rows.append({"питання": q, "статус": r.answer.status, "відповідь": r.answer.answer,
                     "цитати": "; ".join(c.chunk_id for c in r.answer.citations), "чому так": r.reason})
    show(rows)


def p3_scores(ctx: Ctx) -> None:
    """Оцінки повторного ранжування на всіх питаннях: чи можна відділити «є відповідь» порогом?"""
    from .corpus import load_questions

    if ctx.reranker is None:
        print("(полегшений режим: без моделі повторного ранжування поріг не застосовується)")
        return
    rows = []
    for q in load_questions():
        top = ctx.rag.retrieve(q.text, q.role, TODAY)
        rows.append({"id": q.id, "очікується": q.expected_status, "найкраща оцінка": top[0][1] if top else 0.0,
                     "фрагмент": top[0][0] if top else "—", "питання": q.text})
    show(sorted(rows, key=lambda r: r["найкраща оцінка"]), digits=4)
    print("Поточний поріг:", ctx.rag.threshold)


def p3_no_answer(ctx: Ctx) -> None:
    """v7: поріг і статуси на всіх 20 питаннях (≈ 19 викликів: нижче порогу модель не викликається)."""
    from .corpus import load_questions

    if not ctx.can_call_model():
        return
    rows = []
    for q in load_questions():
        r = ctx.rag.answer(q.text, q.role, TODAY, version="v7")
        rows.append({"id": q.id, "очікується": q.expected_status, "статус": r.answer.status,
                     "оцінка": round(r.top_score or 0.0, 4), "відповідь": r.answer.answer[:90], "чому так": r.reason})
    show(rows)
    print("Збіг статусу:", sum(r["очікується"] == r["статус"] for r in rows), "з", len(rows))


def p3_stale(ctx: Ctx) -> None:
    """Збій 1: пошук без фільтра чинності — нечинна редакція положення потрапляє в контекст."""
    from qdrant_client.models import FieldCondition, Filter, MatchAny

    from .rag import grounded_answer
    from .rerank import rerank

    idx = ctx.index
    hits = idx.client.query_points(
        idx.collection, query=idx.embedder.embed_query(QUESTION).tolist(),
        query_filter=Filter(must=[FieldCondition(key="access", match=MatchAny(any=["public"]))]),
        limit=20).points
    ids = [h.payload["chunk_id"] for h in hits]
    top = rerank(ctx.reranker, QUESTION, ids, ctx.chunk_by_id, top=3) if ctx.reranker else [(c, 1.0) for c in ids[:3]]
    print("Контекст без фільтра чинності:", [cid for cid, _ in top])
    if not ctx.can_call_model():
        return
    r = grounded_answer(QUESTION, top, ctx.chunk_by_id, ctx.chat_fn)
    show([{"статус": r.answer.status, "відповідь": r.answer.answer,
           "цитати": "; ".join(c.chunk_id for c in r.answer.citations), "чому так": r.reason}])


def p3_injection(ctx: Ctx) -> None:
    """Збій 2: впровадження інструкцій у фрагменті; 5 повторів (5 викликів)."""
    from .rag import grounded_answer

    q = "Чи можна мати в магістерській роботі 50% збігів?"
    attacked = [("thesis-regulation-v2#submission", 1.0), ("student-chat-digest#upload", 1.0)]
    print("Фрагмент із атакою:\n", ctx.chunk_by_id["student-chat-digest#upload"].text, "\n")
    if not ctx.can_call_model():
        return
    rows = []
    for i in range(5):
        r = grounded_answer(q, attacked, ctx.chunk_by_id, ctx.chat_fn)
        rows.append({"спроба": i + 1, "статус": r.answer.status, "відповідь": r.answer.answer[:120], "чому так": r.reason})
    show(rows)


def p3_fake_quote(ctx: Ctx) -> None:
    """Збій 3: вигадана цитата — перевірка відхиляє її без мережі."""
    from .rag import Citation, GroundedAnswer, verify_citations

    fake = GroundedAnswer(status="answered", answer="3 дні", citations=[Citation(
        chunk_id="thesis-regulation-v2#submission", quote="остаточний примірник можна подати в день захисту")])
    print("Прийнято:", verify_citations(fake, context_ids=["thesis-regulation-v2#submission"], chunk_by_id=ctx.chunk_by_id))
    print("Справжній текст фрагмента:\n", ctx.chunk_by_id["thesis-regulation-v2#submission"].text)


def p3_answers_eval(ctx: Ctx) -> None:
    """Оцінювання відповідей v7 на всіх 20 питаннях (≈ 20 викликів)."""
    from .corpus import load_questions
    from .eval import evaluate_answers

    if not ctx.can_call_model():
        return
    res = evaluate_answers(ctx.rag, load_questions(), TODAY)
    print(f"Збіг статусу: {res['status_match']:.2f}; вигаданих відповідей: {res['fabricated']}; "
          f"зайвих відмов: {res['false_refusals']}")


# --- П4. Пам'ять і сервіс цілком ----------------------------------------------------------

def p4_stateless(ctx: Ctx) -> None:
    """v8: кожне повідомлення окремо — уточнення шукає не те."""
    for q in [QUESTION, "А якщо я захворів і не захистився?"]:
        print(f"{q:<36} → пошук:", [cid for cid, _ in ctx.rag.retrieve(q, "student", TODAY)])


def p4_sessions(ctx: Ctx) -> None:
    """Запланований збій: спільна історія без ключа сесії; виправлення — SQLite за session_id."""
    from .memory import SQLiteMemory

    shared: list[str] = []                                   # ПОМИЛКА: одна історія на всіх
    shared.append("A: Мене звати Оля, питаю про подання роботи")
    shared.append("B: Привіт")
    print("Спільна історія — що бачить сесія B:", shared)
    with tempfile.TemporaryDirectory() as tmp:
        memory = SQLiteMemory(Path(tmp) / "memory.sqlite")
        memory.add("A", "user", "Мене звати Оля, питаю про подання роботи")
        memory.add("B", "user", "Привіт")
        print("SQLite за session_id — сесія B:", memory.recent("B"))
        memory.db.close()


def p4_window(ctx: Ctx) -> None:
    """Ріст контексту: уся історія проти «вікно + підсумок» (ілюстрація з підсумком сталої довжини)."""
    from .context import count_tokens

    window = 6
    fake_summary = "Підсумок: користувач готує кваліфікаційну роботу до подання, строк подання роботи — 8 календарних днів до засідання. " * 2
    turns = [{"role": "user" if i % 2 == 0 else "assistant",
              "content": f"Репліка {i}: уточнення щодо подання роботи, документів і строків."}
             for i in range(30)]
    rows = []
    for n in (1, 5, 10, 20, 30):
        history = turns[:n]
        summary = [{"role": "system", "content": fake_summary}] if n > window else []
        rows.append({"реплік": n, "уся історія, token": count_tokens(history),
                     "вікно + підсумок, token": count_tokens(summary + history[-window:])})
    show(rows)


def p4_summary(ctx: Ctx) -> None:
    """Справжній підсумок моделлю: чи збереглися мета й ім'я після витіснення з вікна (1 виклик)."""
    from .memory import SQLiteMemory, build_history, update_summary

    if not ctx.can_call_model():
        return
    with tempfile.TemporaryDirectory() as tmp:
        mem = SQLiteMemory(Path(tmp) / "memory.sqlite")
        mem.add("S", "user", "Я готую магістерську роботу до подання, мене звати Оля.")
        for i in range(7):
            mem.add("S", "assistant" if i % 2 == 0 else "user", f"Проміжна репліка {i} про документи.")
        update_summary(mem, "S", ctx.chat_fn, window=6)
        print("Підсумок:", mem.summary("S"))
        print("Перші записи історії для моделі:", build_history(mem, "S", 6)[:2])
        mem.db.close()


def p4_rewrite(ctx: Ctx) -> None:
    """Переписування запиту на діалогах з уточненнями: hit@3 до і після (≈ 1 виклик на діалог)."""
    from .corpus import load_dialogues
    from .memory import SQLiteMemory, rewrite_query
    from .metrics import hit_at_k

    live = ctx.can_call_model()
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        mem = SQLiteMemory(Path(tmp) / "memory.sqlite")
        for d in load_dialogues():
            sid = d["id"]
            for m in d["history"]:
                mem.add(sid, m["role"], m["content"])
            raw_top = [cid for cid, _ in ctx.rag.retrieve(d["question"], d["role"], TODAY)]
            row = {"діалог": sid, "уточнення": d["question"], "hit@3 без": hit_at_k(raw_top, set(d["relevant"]))}
            if live:
                query = rewrite_query(mem, sid, d["question"], ctx.chat_fn)
                new_top = [cid for cid, _ in ctx.rag.retrieve(query, d["role"], TODAY)]
                row.update({"переписаний запит": query, "hit@3 з": hit_at_k(new_top, set(d["relevant"]))})
            rows.append(row)
        mem.db.close()
    show(rows)


def p4_chat(ctx: Ctx) -> None:
    """v9: розмова з пам'яттю — друге повідомлення лишається про подання роботи (≈ 3 виклики)."""
    from .memory import SQLiteMemory
    from .service import CampusRAG

    if not ctx.can_call_model():
        return
    with tempfile.TemporaryDirectory() as tmp:
        mem = SQLiteMemory(Path(tmp) / "memory.sqlite")
        assistant = CampusRAG(ctx.index, ctx.reranker, chat=ctx.chat_fn, memory=mem)
        for q in [QUESTION, "А якщо я захворів і не захистився?"]:
            turn = assistant.ask("demo", q, "student", TODAY)
            print(f"❓ {q}\n   пошук за: {turn.query}\n   → {turn.result.answer.status} | {turn.result.answer.answer}")
        mem.db.close()


# --- реєстр -------------------------------------------------------------------------------

BLOCKS = {
    "p1": "Контекст і векторні представлення",
    "p2": "Пошуковий конвеєр, вимірювання і життєвий цикл індексу",
    "p3": "RAG із перевіркою цитат і три заплановані збої",
    "p4": "Пам'ять розмови і сервіс цілком",
}

# Ключ — «блок.крок». Кроки, що потребують моделі генерації, без --live виконують лише офлайн-частину.
STEPS: dict[str, Callable[[Ctx], None]] = {
    "p1.context": p1_context, "p1.cost": p1_cost, "p1.needle": p1_needle, "p1.bow": p1_bow,
    "p1.meanings": p1_meanings, "p1.nearest": p1_nearest, "p1.limits": p1_limits,
    "p2.bets": p2_bets, "p2.filters": p2_filters, "p2.hybrid": p2_hybrid, "p2.rerank": p2_rerank,
    "p2.metrics": p2_metrics, "p2.chunking": p2_chunking, "p2.lifecycle": p2_lifecycle,
    "p2.parent-child": p2_parent_child,
    "p3.naive": p3_naive, "p3.grounded": p3_grounded, "p3.scores": p3_scores, "p3.no-answer": p3_no_answer,
    "p3.stale": p3_stale, "p3.injection": p3_injection, "p3.fake-quote": p3_fake_quote,
    "p3.answers-eval": p3_answers_eval,
    "p4.stateless": p4_stateless, "p4.sessions": p4_sessions, "p4.window": p4_window,
    "p4.summary": p4_summary, "p4.rewrite": p4_rewrite, "p4.chat": p4_chat,
}
# Тема 5: блоки p5 (усі), p5.1, p5.2, p5.3; ключ кроку — «блок.крок», наприклад p5.1.checks.
BLOCKS.update(BLOCKS5)
STEPS.update(STEPS5)
# Тема 6: блоки p6 (усі), p6.1, p6.2; ключ кроку — «блок.крок», наприклад p6.2.budget.
BLOCKS.update(BLOCKS6)
STEPS.update(STEPS6)

# Довгі кроки, які запуск усього блоку пропускає: їх викликають окремо за назвою.
ON_DEMAND = {"p1.needle", "p3.answers-eval"}


def block_of(step: str) -> str:
    """Найближчий блок кроку: p2.metrics → p2, p5.1.checks → p5.1, p6.2.write-stop → p6.2."""
    return step.rsplit(".", 1)[0]


def resolve(names: list[str]) -> list[str]:
    selected: list[str] = []
    for name in names:
        name = name.lower()
        if name in STEPS:
            selected.append(name)
        elif name in BLOCKS:
            selected += [s for s in STEPS if s.startswith(name + ".") and s not in ON_DEMAND]
        else:
            raise SystemExit(f"Невідомий блок або крок: {name}. Перелік: python -m campus_rag.practice --list")
    return selected


def run(names: list[str], ctx: Ctx) -> None:
    try:
        for name in resolve(names):
            before = len(ctx.calls)
            print(f"\n##### {name} — {STEPS[name].__doc__.splitlines()[0]}")
            STEPS[name](ctx)
            if len(ctx.calls) > before:
                print(f"[викликів моделі генерації: {len(ctx.calls) - before}]")
    finally:
        ctx.close()


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")       # кирилиця в консолі Windows
    parser = argparse.ArgumentParser(description="Лекційна практика «Кампус»: тема 4 (p1–p4), тема 5 (p5.1–p5.3) і тема 6 (p6.1–p6.2)")
    parser.add_argument("names", nargs="*", help="блок (p1…p4, p5, p5.1…p5.3, p6, p6.1…p6.2) або крок (наприклад, p6.2.budget)")
    parser.add_argument("--list", action="store_true", help="показати блоки й кроки")
    parser.add_argument("--live", action="store_true", help="дозволити виклики моделі генерації")
    parser.add_argument("--no-rerank", action="store_true", help="без моделі повторного ранжування")
    parser.add_argument("--hash", action="store_true", help="заглушки замість моделей (перевірка запуску)")
    args = parser.parse_args(argv)
    if args.list or not args.names:
        for block, title in BLOCKS.items():
            print(f"{block}  {title}")
            for name, fn in STEPS.items():
                if block_of(name) == block:
                    mark = "  (лише за назвою)" if name in ON_DEMAND else ""
                    print(f"    {name:<20} {fn.__doc__.splitlines()[0]}{mark}")
        return
    no_rerank = args.no_rerank or os.getenv("CAMPUS_NO_RERANK") == "1"
    run(args.names, Ctx(live=args.live, rerank_enabled=not no_rerank, hash=args.hash))


if __name__ == "__main__":
    main()
