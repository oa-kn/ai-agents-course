"""Тема 7 (TOPIC_CARD.md, розділ 6): блоки коду в лекції, брифі й конспекті збігаються з кодом застосунку.

Матеріали теми 7 перебудовують за карткою етап за етапом (К3 лекція, К5 бриф, К6 конспект). Перевіряються лише
файли з MATERIALS_REBUILT: кожен етап додає свій файл сюди й реєструє блоки в BLOCKS. До того діє лише перевірка,
що кожна функція й константа з розділу 6 картки існує в застосунку (test_card_code_names_exist_in_app).

Порівнюємо синтаксичні дерева (ast), а не текст: перенесення рядків, коментарі й докстрінги не враховуються,
а будь-яка зміна виразу, аргументу чи порядку рядків — так. Режими порівняння:
    EXACT    — функція або константа повністю, включно з підписом функції;
    SHORT    — скорочена функція (скорочення позначено в тексті): кожен рядок, що лишився, є в оригіналі
               в тому самому порядку; підпис функції не порівнюється;
    FRAGMENT — уривок тіла функції без рядка def: ті самі вимоги, що й у SHORT.
Тести читають лише файли: без мережі, моделей і запуску застосунку.
"""

from __future__ import annotations

import ast
import copy
import difflib
import functools
import re
from dataclasses import dataclass
from pathlib import Path

import pytest

APP_DIR = Path(__file__).resolve().parents[1]            # campus-rag
PACKAGE_DIR = APP_DIR / "campus_rag"                     # саме ця копія коду, а не встановлений у venv пакет
TOPIC_DIR = APP_DIR.parents[2]                           # lt07-agent-security-reliability-and-control

LECTURE = "lecture/LECTURE_TEXT.md"
BRIEF = "teacher/PRESENTATION_BRIEF.qmd"
HANDOUT = "student/STUDENT_HANDOUT.md"
# Файли, уже перебудовані за карткою теми 7. К3 додає LECTURE, К5 — BRIEF, К6 — HANDOUT.
MATERIALS_REBUILT: tuple[str, ...] = (LECTURE, BRIEF, HANDOUT)
MATERIALS = MATERIALS_REBUILT

# Тести працюють лише в структурі пакета теми (лекція поруч із застосунком). В окремо скопійованому застосунку
# (робоча копія перевірки, копія студента) матеріалів немає — тести пропускаються, а не шукають їх у чужих папках.
IN_PACKAGE = APP_DIR == TOPIC_DIR / "lecture" / "practice" / "campus-rag" and (TOPIC_DIR / LECTURE).is_file()
pytestmark = pytest.mark.skipif(not IN_PACKAGE, reason="застосунок скопійовано без матеріалів теми")

EXACT, SHORT, FRAGMENT = "exact", "short", "fragment"


@dataclass(frozen=True)
class Part:
    """Що з коду застосунку показує блок: модуль campus_rag, ім'я верхнього рівня, режим порівняння."""

    module: str
    name: str
    mode: str = EXACT


# Реєстр блоків: (файл, початок першого непорожнього рядка блоку) → що блок показує. Відповідає розділу 6 картки.
# Заповнюється на етапах К3, К5, К6 разом із MATERIALS_REBUILT.
BLOCKS: dict[tuple[str, str], list[Part]] = {
    # --- К3: лекція ---
    (LECTURE, "state = new_state("): [Part("agent", "run_agent", FRAGMENT)],                    # §1.1
    (LECTURE, "r = llm.route()"): [Part("lc_model", "chat_model", FRAGMENT)],                   # §1.2
    (LECTURE, "class LangChainLLM"): [Part("lc_model", "LangChainLLM", SHORT)],                 # §1.2
    (LECTURE, "class GraphState"): [Part("agent_graph", "GraphState")],                         # §1.4
    (LECTURE, "def build_graph"): [Part("agent_graph", "build_graph"), Part("agent_graph", "after_model"),
                                   Part("agent_graph", "after_tools"), Part("agent_graph", "after_execute")],  # §1.5
    (LECTURE, "def rates"): [Part("attack_eval", "rates")],                                     # §3.5
    (LECTURE, "TRUSTED_SOURCES"): [Part("security", name) for name in
                                   ("TRUSTED_SOURCES", "ALLOWED_DOMAINS", "TOOL_RISK", "CONSEQUENTIAL",
                                    "ROLE_TOOLS")],                                              # §4.2
    (LECTURE, "Verdict = "): [Part("security", "Verdict"), Part("security", "Decision"),
                              Part("security", "Policy")],                                       # §4.2
    (LECTURE, "@dataclass"): [Part("security", "Taint")],                                       # §4.3
    (LECTURE, "class Guard"): [Part("security", "Guard", SHORT)],                               # §4.4
    (LECTURE, "def tools_node"): [Part("agent_graph", "tools_node")],                           # §4.4
    (LECTURE, "class ApprovalDecision"): [Part("agent_graph", "ApprovalDecision"),
                                          Part("agent_graph", "approval_node")],                 # §5.3
    (LECTURE, "def start"): [Part("agent_graph", "start"), Part("agent_graph", "resume")],      # §5.3
    (LECTURE, "def config_for"): [Part("agent_graph", "config_for")],                           # §5.4
    (LECTURE, "def execute_node"): [Part("agent_graph", "execute_node", SHORT)],                # §5.6
    (LECTURE, "def encrypted_serde"): [Part("agent_graph", "encrypted_serde"),
                                       Part("agent_graph", "sqlite_checkpointer")],             # §6.1
    (LECTURE, "def recover"): [Part("agent_graph", "recover")],                                 # §6.2
    (LECTURE, "def idempotency_key"): [Part("agent_graph", "idempotency_key")],                 # §6.3
    (LECTURE, "REDACTIONS"): [Part("redact", "REDACTIONS"), Part("redact", "redact")],          # §6.5
    # --- К5: бриф, наскрізний сценарій ---
    (BRIEF, "class LangChainLLM"): [Part("lc_model", "LangChainLLM", SHORT)],                     # Адаптер моделі
    (BRIEF, "class GraphState"): [Part("agent_graph", "GraphState")],                           # Стан графа
    (BRIEF, "def build_graph"): [Part("agent_graph", "build_graph"), Part("agent_graph", "after_model"),
                                 Part("agent_graph", "after_tools"), Part("agent_graph", "after_execute")],  # Граф
    (BRIEF, "def rates"): [Part("attack_eval", "rates")],                                       # Дві частки
    (BRIEF, "def tools_node"): [Part("agent_graph", "tools_node")],                             # Policy у вузлі tools
    (BRIEF, "@dataclass"): [Part("security", "Taint")],                                       # Позначка за джерелом
    (BRIEF, "def approval_node"): [Part("agent_graph", "approval_node")],                       # Interrupt в approval
    (BRIEF, "def execute_node"): [Part("agent_graph", "execute_node", SHORT)],                  # Що перевіряє execute
    (BRIEF, "def encrypted_serde"): [Part("agent_graph", "encrypted_serde"),
                                     Part("agent_graph", "sqlite_checkpointer")],               # Технологія: точки
    (BRIEF, "def idempotency_key"): [Part("agent_graph", "idempotency_key")],                   # Ключ ідемпотентності
    (BRIEF, "REDACTIONS"): [Part("redact", "REDACTIONS"), Part("redact", "redact")],            # Маскування журналу
    # --- К6: конспект ---
    (HANDOUT, "def build_graph"): [Part("agent_graph", "build_graph"), Part("agent_graph", "after_model"),
                                   Part("agent_graph", "after_tools"), Part("agent_graph", "after_execute")],  # §1.3
    (HANDOUT, "def rates"): [Part("attack_eval", "rates")],                                     # §3.4
    (HANDOUT, "def idempotency_key"): [Part("agent_graph", "idempotency_key")],                 # §6.3
}


# --- блоки Python у матеріалах ------------------------------------------------------------------

FENCE_OPEN = re.compile(r"^(```|~~~)\s*(?:python|\{\s*\.?python\b[^}]*\})\s*$")


@dataclass(frozen=True)
class Block:
    file: str
    line: int                  # номер першого рядка коду у файлі (від 1)
    code: str

    @property
    def first_line(self) -> str:
        return next((line.strip() for line in self.code.splitlines() if line.strip()), "")

    @property
    def where(self) -> str:
        return f"{self.file}:{self.line}"


def python_blocks(rel: str) -> list[Block]:
    path = TOPIC_DIR / rel
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    blocks, i = [], 0
    while i < len(lines):
        if match := FENCE_OPEN.match(lines[i]):
            fence = match.group(1)
            j = i + 1
            while j < len(lines) and lines[j].strip() != fence:
                j += 1
            blocks.append(Block(rel, i + 2, "\n".join(lines[i + 1:j])))
            i = j + 1
        else:
            i += 1
    return blocks


ALL_BLOCKS = [block for rel in MATERIALS for block in python_blocks(rel)] if IN_PACKAGE else []


def parts_for(block: Block) -> list[list[Part]]:
    return [parts for (rel, start), parts in BLOCKS.items()
            if rel == block.file and block.first_line.startswith(start)]


# --- нормалізація дерева ------------------------------------------------------------------------

class _Normalize(ast.NodeTransformer):
    """Прибирає те, що не є кодом: докстрінги; зводить f-рядки, розбиті перенесенням, до одного вигляду."""

    def visit_JoinedStr(self, node: ast.JoinedStr) -> ast.AST:
        self.generic_visit(node)
        values: list[ast.expr] = []
        for value in node.values:
            if isinstance(value, ast.Constant) and values and isinstance(values[-1], ast.Constant):
                values[-1] = ast.Constant(values[-1].value + value.value)
            else:
                values.append(value)
        if all(isinstance(value, ast.Constant) for value in values):
            return ast.Constant("".join(value.value for value in values))
        node.values = values
        return node

    def _without_docstring(self, node):
        self.generic_visit(node)
        body = node.body
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                and isinstance(body[0].value.value, str):
            node.body = body[1:] or [ast.Pass()]
        return node

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _without_docstring


def normalize(tree: ast.AST) -> ast.AST:
    return ast.fix_missing_locations(_Normalize().visit(tree))


@functools.cache
def module_tree(module: str) -> ast.Module:
    return normalize(ast.parse((PACKAGE_DIR / f"{module}.py").read_text(encoding="utf-8")))


def top_name(node: ast.stmt) -> str | None:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return node.name
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
        return node.targets[0].id
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return node.target.id
    return None


def source_node(part: Part) -> ast.stmt:
    for node in module_tree(part.module).body:
        if top_name(node) == part.name:
            return node
    raise AssertionError(f"У campus_rag/{part.module}.py немає {part.name}")


# --- порівняння ---------------------------------------------------------------------------------

BLOCK_FIELDS = ("body", "orelse", "handlers", "finalbody", "cases")


def _first_line(node: ast.AST) -> str:
    return ast.unparse(node).splitlines()[0]


def flatten(stmts: list[ast.stmt]) -> list[tuple[str, str]]:
    """Рядки коду по порядку: простий оператор цілком, складений — заголовок і далі вкладені рядки.
    Кожен елемент — (ключ для порівняння, текст для повідомлення)."""
    out: list[tuple[str, str]] = []
    for s in stmts:
        if isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and s.value.value is Ellipsis:
            continue                                            # «...» у скороченому блоці
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.append((f"def {s.name}", f"def {s.name}(…)"))
            out += flatten(s.body)
            continue
        if not any(isinstance(getattr(s, f, None), list) for f in BLOCK_FIELDS):
            out.append((ast.dump(s), _first_line(s)))
            continue
        head = copy.copy(s)
        for f in BLOCK_FIELDS:
            if hasattr(head, f):
                setattr(head, f, [])
        out.append((ast.dump(head), _first_line(s)))
        out += flatten(getattr(s, "body", []))
        for handler in getattr(s, "handlers", []):
            bare = copy.copy(handler)
            bare.body = []
            out.append((ast.dump(bare), "except …"))
            out += flatten(handler.body)
        if getattr(s, "orelse", None):
            out.append(("else", "else:"))
            out += flatten(s.orelse)
        if getattr(s, "finalbody", None):
            out.append(("finally", "finally:"))
            out += flatten(s.finalbody)
    return out


def check_exact(shown: ast.stmt, src: ast.stmt, where: str) -> list[str]:
    if ast.dump(shown) == ast.dump(src):
        return []
    diff = difflib.unified_diff(ast.unparse(src).splitlines(), ast.unparse(shown).splitlines(),
                                "застосунок", where, lineterm="")
    return [f"{where}: {top_name(src)} не збігається з кодом застосунку\n" + "\n".join(diff)]


def check_subsequence(shown: list[ast.stmt], src: list[ast.stmt], where: str, label: str) -> list[str]:
    src_items, pos = flatten(src), 0
    for key, text in flatten(shown):
        while pos < len(src_items) and src_items[pos][0] != key:
            pos += 1
        if pos == len(src_items):
            return [f"{where}: у {label} немає рядка або він стоїть в іншому порядку: {text}"]
        pos += 1
    return []


def compare(block: Block, parts: list[Part]) -> list[str]:
    try:
        tree = normalize(ast.parse(block.code))
    except SyntaxError as err:
        return [f"{block.where}: блок не розбирається як Python: {err}"]
    named = {part.name: part for part in parts if part.mode != FRAGMENT}
    fragment = next((part for part in parts if part.mode == FRAGMENT), None)
    problems, rest, used = [], [], set()
    for node in tree.body:
        part = named.get(top_name(node))
        if part is None:
            rest.append(node)
            continue
        used.add(part.name)
        src = source_node(part)
        if part.mode == EXACT:
            problems += check_exact(node, src, block.where)
        else:
            problems += check_subsequence(node.body, src.body, block.where, f"{part.module}.{part.name}")
    if missing := sorted(set(named) - used):
        problems.append(f"{block.where}: у блоці немає очікуваних {missing}")
    if rest and fragment is None:
        problems.append(f"{block.where}: рядки поза зареєстрованими частинами: {_first_line(rest[0])}")
    elif rest:
        problems += check_subsequence(rest, source_node(fragment).body, block.where,
                                      f"{fragment.module}.{fragment.name}")
    elif fragment is not None:
        problems.append(f"{block.where}: немає уривка {fragment.module}.{fragment.name}")
    return problems


# --- тести --------------------------------------------------------------------------------------

def test_materials_have_python_blocks():
    """Захист від порожнього проходу: кожен перебудований файл (крім брифу в студентській копії) має блоки коду."""
    files = {block.file for block in ALL_BLOCKS}
    expected = {rel for rel in MATERIALS_REBUILT if rel != BRIEF or (TOPIC_DIR / BRIEF).is_file()}
    assert expected <= files


def card_code_rows() -> list[tuple[str, str]]:
    """(ім'я, модуль) з таблиці розділу 6 картки; «Policy.check» — метод check класу Policy."""
    text = (TOPIC_DIR / "TOPIC_CARD.md").read_text(encoding="utf-8")
    section = text.split("## 6.", 1)[1].split("\n## ", 1)[0].split("\n### ", 1)[0]
    rows = []
    for row in section.splitlines():
        cells = row.split("|")
        if len(cells) > 3 and "`" in cells[1] and (module := re.search(r"`(\w+)\.py`", cells[2])):
            rows += [(name, module.group(1)) for name in re.findall(r"`([\w.]+)`", cells[1])]
    return rows


def test_card_code_names_exist_in_app():
    """Кожна функція, клас, метод чи константа з розділу 6 картки є у вказаному модулі застосунку."""
    if not (TOPIC_DIR / "TOPIC_CARD.md").is_file():
        pytest.skip("картки теми в цій копії немає")
    rows = card_code_rows()
    assert len(rows) >= 13, rows
    missing = []
    for name, module in rows:
        head, _, method = name.partition(".")
        try:
            node = source_node(Part(module, head))
        except AssertionError:
            missing.append(f"{module}.{name}")
            continue
        if method and not any(isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == method
                              for item in getattr(node, "body", [])):
            missing.append(f"{module}.{name}")
    assert not missing, f"у застосунку немає: {missing}"


def test_every_python_block_is_registered():
    problems = []
    for block in ALL_BLOCKS:
        found = len(parts_for(block))
        if found != 1:
            state = "не зареєстровано в BLOCKS" if found == 0 else "кілька записів у BLOCKS"
            problems.append(f"{block.where} «{block.first_line[:60]}»: {state}")
    for rel, start in BLOCKS:
        if (TOPIC_DIR / rel).is_file() and not any(
                block.file == rel and block.first_line.startswith(start) for block in ALL_BLOCKS):
            problems.append(f"{rel}: блоку «{start}» більше немає — оновіть BLOCKS і розділ 6 картки")
    assert not problems, "\n".join(problems)


def test_card_code_table_is_covered():
    """Кожна функція чи константа з розділу 6 картки перевіряється хоча б в одному блоці."""
    card = TOPIC_DIR / "TOPIC_CARD.md"
    if not card.is_file():
        pytest.skip("картки теми в цій копії немає")
    if LECTURE not in MATERIALS_REBUILT:
        pytest.skip("лекцію теми 7 ще не перебудовано за карткою (К3)")
    text = card.read_text(encoding="utf-8")
    section = text.split("## 6.", 1)[1].split("\n## ", 1)[0]
    names = set()
    for row in section.splitlines():
        cells = row.split("|")
        if len(cells) > 2 and "`" in cells[1]:
            names |= {name for name in re.findall(r"`([^`]+)`", cells[1]) if name.isidentifier()}
    covered = {part.name for parts in BLOCKS.values() for part in parts}
    assert names, "у розділі 6 картки не знайдено таблиці коду"
    assert not names - covered, f"не перевіряються: {sorted(names - covered)}"


@pytest.mark.parametrize("block", ALL_BLOCKS, ids=lambda block: block.where)
def test_code_block_matches_app(block):
    found = parts_for(block)
    if len(found) != 1:
        pytest.skip("блок не зареєстровано — див. test_every_python_block_is_registered")
    problems = compare(block, found[0])
    assert not problems, "\n\n".join(problems)
