# Розгортання навчального середовища

Це єдина інструкція для Windows, macOS і Linux. Після виконання ви матимете Python `3.14.7`, локальне середовище `.venv`, JupyterLab, kernel `Python (AI Agents Course)` і приватний файл `.env`.

## Перед початком

- Отримайте доступ до приватного репозиторію від викладача.
- Підготуйте HTTPS-адресу репозиторію замість `<REPOSITORY_URL>`.
- Усі LLM-вправи виконуються live з явно вказаною моделлю.
- Використовуйте лише власний ключ вибраного сервісу. Локальний Ollama не потребує API-ключа; `openrouter/free` дає обмежений безкоштовний API-шлях.

## Windows PowerShell

1. Встановіть [Git for Windows](https://git-scm.com/download/win), відкрийте нове вікно PowerShell і перевірте:

   ```powershell
   git --version
   ```

2. Встановіть `uv`, перезапустіть PowerShell і перевірте версію:

   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   uv --version
   ```

3. Клонуйте репозиторій і встановіть залежності:

   ```powershell
   git clone <REPOSITORY_URL>
   Set-Location ai-agents-course
   uv python install 3.14.7
   uv sync --group dev
   ```

4. Створіть приватний `.env`:

   ```powershell
   Copy-Item -LiteralPath .env.example -Destination .env
   notepad .env
   git check-ignore -v .env
   ```

## Windows Command Prompt

1. Встановіть [Git for Windows](https://git-scm.com/download/win), відкрийте нове вікно Command Prompt і перевірте:

   ```bat
   git --version
   ```

2. Встановіть `uv`, перезапустіть Command Prompt і перевірте версію:

   ```bat
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   uv --version
   ```

3. Клонуйте репозиторій і встановіть залежності:

   ```bat
   git clone <REPOSITORY_URL>
   cd ai-agents-course
   uv python install 3.14.7
   uv sync --group dev
   ```

4. Створіть приватний `.env`:

   ```bat
   copy .env.example .env
   notepad .env
   git check-ignore -v .env
   ```

## macOS

1. Відкрийте Terminal, встановіть Command Line Tools і `uv`, потім перезапустіть Terminal:

   ```bash
   xcode-select --install
   git --version
   curl -LsSf https://astral.sh/uv/install.sh | sh
   uv --version
   ```

2. Клонуйте репозиторій і встановіть залежності:

   ```bash
   git clone <REPOSITORY_URL>
   cd ai-agents-course
   uv python install 3.14.7
   uv sync --group dev
   ```

3. Створіть приватний `.env`:

   ```bash
   cp .env.example .env
   open -e .env
   git check-ignore -v .env
   ```

## Linux

Приклади системних команд наведено для Ubuntu/Debian. В іншому дистрибутиві встановіть `git` і `curl` через його package manager.

1. Відкрийте Terminal, встановіть Git, `curl` і `uv`, потім перезапустіть Terminal:

   ```bash
   sudo apt update
   sudo apt install -y git curl
   curl -LsSf https://astral.sh/uv/install.sh | sh
   git --version
   uv --version
   ```

2. Клонуйте репозиторій і встановіть залежності:

   ```bash
   git clone <REPOSITORY_URL>
   cd ai-agents-course
   uv python install 3.14.7
   uv sync --group dev
   ```

3. Створіть приватний `.env`:

   ```bash
   cp .env.example .env
   nano .env
   git check-ignore -v .env
   ```

## Налаштуйте API або локальний Ollama

Файл `.env` створюється з безпечного `.env.example`. Основний шлях використовує OpenAI, тому заповніть:

```dotenv
OPENAI_API_KEY=<ваш локальний ключ>
```

Як альтернативу можна додати лише один потрібний ключ:

```dotenv
OPENROUTER_API_KEY=<ваш локальний ключ>
DEEPSEEK_API_KEY=<ваш локальний ключ>
```

`openrouter/free` дає безкоштовні low-volume live requests із мінливими rate limits і доступністю моделей. DeepSeek є окремим бюджетним API, але не гарантовано безкоштовним. Назву моделі змініть безпосередньо у notebook: model names не зберігаються в `.env`.

Для локального Ollama запустіть application **або** `ollama serve`, а потім в іншому terminal виконайте:

```text
ollama --version
ollama pull llama3.2:3b
ollama list
ollama run llama3.2:3b "Відповідай лише одним словом: READY"
```

Перевірка local API у Windows PowerShell: `Invoke-RestMethod http://localhost:11434/api/tags`; у macOS/Linux: `curl http://localhost:11434/api/tags`. У notebook значення `OLLAMA_MODEL` має буквально збігатися з назвою у `ollama list`. Якщо port `11434` already in use, server, імовірно, вже запущений — не запускайте другу копію.

Notebook 1 окремо повторює той самий prompt п’ять разів із `temperature=0` і `seed=42`. Один унікальний output є позитивним результатом для поточної model/runtime configuration, але після зміни моделі, Ollama version, hardware/backend або prompt template тест треба повторити.

Усі LLM examples виконуються live; контрольовані invalid output/timeout scenarios є лише явно позначеними application tests, а не підготовленими відповідями моделі.

Ніколи не додавайте ключі в notebook, код, screenshot, commit або повідомлення групи.

## Зареєструйте kernel і перевірте середовище

Ці команди однакові в усіх системах:

```text
uv run python -m ipykernel install --user --name ai-agents-course --display-name "Python (AI Agents Course)"
uv run python -c "import sys; from dotenv import load_dotenv; import openai; load_dotenv(); print(sys.version); print('Environment is ready')"
uv run jupyter lab
```

Очікувано: Python `3.14.7`, повідомлення `Environment is ready` і запуск JupyterLab. У notebook виберіть kernel **Python (AI Agents Course)**. Для зупинки сервера натисніть `Ctrl+C` (`Control+C` у macOS).

## Оновлення репозиторію

```text
git pull --ff-only
uv sync --group dev
```

## Безпека перед commit

```text
git status --short
git check-ignore -v .env
```

`.env` не повинен з’являтися у `git status`, а друга команда має показати правило з `.gitignore`. Якщо ключ випадково потрапив у Git, негайно відкличте його в кабінеті провайдера та повідомте викладача: простого видалення з файла недостатньо.

## Типові проблеми

- `git` або `uv` не знайдено: закрийте термінал і відкрийте новий після встановлення.
- Kernel не видно: повторіть команду `ipykernel install` і перезапустіть JupyterLab.
- `AuthenticationError` або HTTP `401`: перевірте точну пару provider/key (`OPENAI_API_KEY`, `OPENROUTER_API_KEY` або `DEEPSEEK_API_KEY`) і відповідний `base_url`; ключ одного provider не працює з endpoint іншого.
- Після зміни `.env` виконайте **Restart Kernel** і запустіть notebook зверху вниз. У навчальних notebooks використовується `load_dotenv(override=True)`, щоб старі змінні процесу не перекривали локальну конфігурацію.
- У значенні key не додавайте `Bearer `: SDK додає authorization header сам. Перевірте, що немає пробілів на початку/в кінці, key не відкликано й він має доступ до потрібного project/model.
- `401` означає authentication failure; `403` — брак permission; `429` — rate limit, quota або credits, а не неправильний key. Notebook 1 перевіряє це без показу ключа через endpoint списку моделей.
- ChatGPT subscription не є OpenAI API credit. Для live OpenAI cells потрібні окремі API key і billing/quota у platform account.
- Немає платного API-ключа: використовуйте локальний Ollama або `openrouter/free`; якщо live-модель недоступна, notebook має чесно показати `skipped/not run`.
- У Linux бракує системної бібліотеки: встановіть пакет, названий у повідомленні про помилку, через package manager дистрибутива.

Офіційні довідки: [OpenAI — incorrect API key](https://help.openai.com/en/articles/6882433-incorrect-api-key-provided), [OpenAI — окремий billing ChatGPT/API](https://help.openai.com/en/articles/9039756), [OpenRouter authentication](https://openrouter.ai/docs/api/api-reference/api-keys/get-current-key), [DeepSeek quickstart](https://api-docs.deepseek.com/), [Ollama OpenAI compatibility](https://docs.ollama.com/api/openai-compatibility) та [Ollama local authentication](https://docs.ollama.com/api/authentication).
