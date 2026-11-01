"""Оцінювання на еталонному наборі: `python -m campus_rag.eval`.

Без прапорців рахує метрики пошуку v0–v4 (без мережі після першого завантаження моделей).
  --chunking fixed   той самий розрахунок для поділу фіксованої довжини (конфігурація A)
  --chunking fixed-enriched   фіксовані межі + назва й заголовок (конфігурація B)
  --no-rerank        пропустити v4 (якщо модель повторного ранжування не вміщується в пам'ять)
  --answers          додатково оцінити відповіді v7 (потрібні ключ і мережа, див. LECTURE_PRACTICE_GUIDE.md, крок 5)
  --hash             заглушка замість моделей: перевірити, що все запускається, без завантажень
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import date

from .config import EVAL_TODAY, RESULTS_DIR, load_env

load_env()                         # до імпорту rag: поріг NO_ANSWER_THRESHOLD береться з .env
from .corpus import Chunk, Question, load_chunks, load_questions
from .index import CampusIndex, is_allowed
from .metrics import average_precision, hit_at_k, mean, reciprocal_rank
from .rag import normalize
from .search import FILTERED, VERSIONS, search


def relevant_ids(q: Question, chunks: list[Chunk], chunking: str) -> set[str]:
    """Для поділу за заголовками — ідентифікатори з еталону; для fixed — фрагменти з фразою відповіді."""
    if chunking == "headings":
        return set(q.relevant)
    return {c.chunk_id for c in chunks
            if any(normalize(e) in normalize(c.text) for e in q.evidence)}


def evaluate_retrieval(index: CampusIndex, questions: list[Question], versions: list[str],
                       today: date = EVAL_TODAY, reranker=None, chunking: str = "headings",
                       k: int = 3) -> dict:
    """Для кожної версії: hit@k, MRR, MAP, кількість витоків і розріз за типами питань."""
    report = {}
    for version in versions:
        per_question, by_type = [], defaultdict(list)
        leaks = 0
        for q in questions:
            ranked = [cid for cid, _ in search(index, q.text, q.role, today, k=20,
                                               version=version, reranker=reranker)]
            leaked = [cid for cid in ranked[:k]
                      if not is_allowed(index.chunk_by_id[cid], q.role, today)]
            leaks += len(leaked)
            rel = relevant_ids(q, index.chunks, chunking)
            row = {"id": q.id, "type": q.type, "top": ranked[:k], "leaked": leaked}
            if rel:                                  # питання без відповіді не входять у hit/MRR
                row.update(hit=hit_at_k(ranked, rel, k), rr=reciprocal_rank(ranked, rel, k),
                           ap=average_precision(ranked, rel, k))
                by_type[q.type].append(row["hit"])
            per_question.append(row)
        scored = [r for r in per_question if "hit" in r]
        report[version] = {
            "name": VERSIONS[version],
            "total_questions": len(questions),
            "scored_questions": len(scored),
            "cutoff": k,
            f"hit@{k}": mean([r["hit"] for r in scored]),
            "MRR": mean([r["rr"] for r in scored]),
            "MAP": mean([r["ap"] for r in scored]),
            "leaks": leaks,
            "by_type": {t: mean(v) for t, v in sorted(by_type.items())},
            "questions": per_question,
        }
    return report


def evaluate_answers(rag, questions: list[Question], today: date = EVAL_TODAY) -> dict:
    """Відповіді v7: збіг статусу, вигадані відповіді, зайві відмови."""
    rows = []
    for q in questions:
        result = rag.answer(q.text, q.role, today, version="v7")
        model = result.model_answer
        rows.append({"id": q.id, "expected": q.expected_status, "status": result.answer.status,
                     "reason": result.reason, "answer": result.answer.answer,
                     "top_score": result.top_score, "context": result.context_ids,
                     "model_answer": model.model_dump() if model else None})
    expected_none = [r for r in rows if r["expected"] == "no_answer"]
    expected_ans = [r for r in rows if r["expected"] == "answered"]
    return {
        "status_match": mean([r["status"] == r["expected"] for r in rows]),
        "fabricated": sum(r["status"] == "answered" for r in expected_none),
        "false_refusals": sum(r["status"] == "no_answer" for r in expected_ans),
        "rows": rows,
    }


def print_retrieval(report: dict, k: int = 3) -> None:
    for version, r in report.items():
        if "scored_questions" in r:
            print(f"{version}: пошукові метрики — {r['scored_questions']} із {r['total_questions']} питань; "
                  f"питання без еталонних фрагментів оцінюємо окремо за статусом відповіді")
    print(f"{'версія':<6} {'пошук':<30} {f'hit@{k}':>6} {f'MRR@{k}':>6} {f'MAP@{k}':>6} {'витоки':>7}")
    for version, r in report.items():
        mark = "" if version in FILTERED else "  (без фільтрів)"
        print(f"{version:<6} {r['name']:<30} {r[f'hit@{k}']:>6.2f} {r['MRR']:>6.2f} "
              f"{r['MAP']:>6.2f} {r['leaks']:>7}{mark}")
    types = sorted({t for r in report.values() for t in r["by_type"]})
    print(f"\nhit@{k} за типами питань:")
    print(f"{'версія':<6} " + " ".join(f"{t:>11}" for t in types))
    for version, r in report.items():
        print(f"{version:<6} " + " ".join(f"{r['by_type'].get(t, 0):>11.2f}" for t in types))


def main() -> None:
    parser = argparse.ArgumentParser(description="Оцінювання лекційного коду «Кампус»")
    parser.add_argument("--chunking", choices=["headings", "fixed", "fixed-enriched"],
                        default="headings")
    parser.add_argument("--no-rerank", action="store_true")
    parser.add_argument("--answers", action="store_true")
    parser.add_argument("--hash", action="store_true")
    args = parser.parse_args()
    load_env()

    from .embeddings import get_embedder
    from .rerank import KeywordOverlapReranker, Reranker

    questions = load_questions()
    chunks = load_chunks(args.chunking)
    embedder = get_embedder("hash" if args.hash else "e5")
    index = CampusIndex(chunks, embedder, path=None)          # окремий індекс у пам'яті
    reranker = None
    versions = ["v0", "v1", "v2", "v3"]
    if not args.no_rerank:
        reranker = KeywordOverlapReranker() if args.hash else Reranker()
        versions.append("v4")

    print(f"Поділ: {args.chunking}; фрагментів: {len(chunks)}; модель векторів: {embedder.name}; "
          f"дата: {EVAL_TODAY}; питань: {len(questions)}\n")
    report = evaluate_retrieval(index, questions, versions, reranker=reranker,
                                chunking=args.chunking)
    print_retrieval(report)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULTS_DIR / f"retrieval-{args.chunking}{'-hash' if args.hash else ''}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nДеталі за кожним питанням: {out}")

    if args.answers:
        from .service import CampusRAG

        answers = evaluate_answers(CampusRAG(index, reranker), questions)
        print(f"\nВідповіді v7: збіг статусу {answers['status_match']:.2f}, "
              f"вигаданих відповідей {answers['fabricated']}, зайвих відмов {answers['false_refusals']}")
        out = RESULTS_DIR / "answers-v7.json"
        out.write_text(json.dumps(answers, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Деталі: {out}")


if __name__ == "__main__":
    main()
