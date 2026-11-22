"""Сталі налаштування сервісу. Модель і провайдер задаються тут або параметром запуску, не в .env."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "data" / "docs"
EVAL_SET = ROOT / "data" / "eval" / "questions.jsonl"
EDITIONS_DIR = ROOT / "data" / "editions"
VAR_DIR = ROOT / "var"
RESULTS_DIR = ROOT / "results"

PORT = 8510  # 8000 + тема × 100 + 10 (правило курсу)

# Моделі Hugging Face (локально через sentence-transformers)
EMBED_MODEL = "intfloat/multilingual-e5-small"
RERANK_MODEL = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"

# Пошук
TOP_K = 3            # стільки фрагментів отримує модель і стільки повертає поле retrieved
CANDIDATES = 20      # кандидатів для злиття й повторного ранжування
RRF_K = 60           # константа Reciprocal Rank Fusion
DEFAULT_MODE = "hybrid+rerank"
MODES = ("keyword", "vector", "hybrid", "hybrid+rerank")

# Провайдери LLM: обидва через Responses API одним клієнтом openai.
# Ключ береться з .env (лише ключ!), модель і адреса — тут або параметром --model / --base-url.
PROVIDERS = {
    "openrouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "key_env": "OPENROUTER_API_KEY",
        "model": "apodex/apodex-1.1-mini:free",
    },
    "openai": {
        "base_url": "https://api.openai.com/v1",
        "key_env": "OPENAI_API_KEY",
        "model": "gpt-6.1-terra",
    },
}
LLM_TIMEOUT_S = 45.0
LLM_MAX_RETRIES = 1   # не більше одного повтору для тимчасових збоїв

# Очікувані дії
ACTION_TTL_MIN = 10

# MCP
MCP_START_TIMEOUT_S = 90.0   # перший запуск власного сервера завантажує моделі
MCP_CALL_TIMEOUT_S = 20.0
EXTERNAL_TIMEOUT_S = 10.0    # обмін із MCP зовнішнього сервісу
FS_PACKAGE = "@modelcontextprotocol/server-filesystem"
FS_PACKAGE_VERSION = "2.1.0"
OPENLIBRARY_URL = "https://openlibrary.org"


def load_env() -> None:
    """Ключі з .env: спершу папка сервісу, потім корінь fork курсу (найближчий .env угору по дереву)."""
    from dotenv import load_dotenv

    for folder in (ROOT, *ROOT.parents):
        if (folder / ".env").is_file():
            load_dotenv(folder / ".env", override=True)
            return
