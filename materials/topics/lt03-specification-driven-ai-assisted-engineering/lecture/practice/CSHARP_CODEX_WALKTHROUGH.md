# C#/.NET-прохід із Codex CLI

Це окремий факультативний маршрут для групи, яка працює на C#. Він показує ту саму межу між контрактом, пропозицією парсера, перевіркою застосунку й збереженим результатом, що й основний Python-прохід, без потреби читати Python-код. Для роботи з кодом тут використовується лише Codex CLI. Це додаткове відтворення поза основними 80 хв; Python-шлях і його повний eval залишаються основними.

Проєкт розташовано в [`task-tracker/csharp-bridge/`](task-tracker/csharp-bridge/). Скорочені вимоги записано в [`SPEC.md`](task-tracker/csharp-bridge/SPEC.md). Повна поведінка з retry, `rules_fallback`, усіма станами збою та live eval залишається в Python-проєкті; C#-міст не є її другою повною реалізацією.

## Що показує приклад

`POST /tasks/parse` має той самий формат відповіді, що й у Python. `ITaskParser` підставляється через ASP.NET Core; для відтворюваного заняття використовується `DemoTaskParser`, яка навмисно пропонує неправильну дату й нейтральний пріоритет. Правила застосунку (policy) у `TaskPolicy` виправляють однозначні сигнали `до <дня>` та низького пріоритету; обробку строго наступного дня тижня викладач показує через незалежний тест і короткий Codex-прохід. `TaskStore` зберігає перевірений результат. Заглушка не є живою моделлю: вона дає змогу перевірити межу контролю без ключа й мережі.

## 1. Передумови й робоча копія

Потрібні Git for Windows, .NET 10 SDK, Node.js/npm і доступ до Codex CLI. Цей короткий маршрут використовує вимоги з `SPEC.md` і не потребує встановлення Python-пакетів або Spec Kit CLI.

У PowerShell створіть окрему копію C#-проєкту поза репозиторієм курсу. Замініть `<репозиторій-курсу>` фактичним шляхом до checkout:

```powershell
$Source = "<репозиторій-курсу>\materials\topics\lt03-specification-driven-ai-assisted-engineering\lecture\practice\task-tracker\csharp-bridge"
$Work = Join-Path $env:USERPROFILE 'sdd-demo\task-tracker-csharp'
if (Test-Path -LiteralPath $Work) { throw 'Оберіть нову порожню теку для C#-містка' }
New-Item -ItemType Directory -Path (Split-Path $Work) -Force | Out-Null
robocopy $Source $Work /E /XD bin obj .vs .git /XF .env
if ($LASTEXITCODE -ge 8) { throw 'Не вдалося скопіювати C#-місток' }
Set-Location $Work
git init
git add .
git commit -m "00_start: csharp task tracker bridge"
```

Відкрийте `$Work` у Codex CLI. Для цього маршруту не запускайте інший агент для програмування (coding agent).

## 2. Запуск і перевірка готового містка

Відновіть залежності тестового проєкту й запустіть інтеграційні тести:

```powershell
dotnet test .\TaskTracker.Api.Tests\TaskTracker.Api.Tests.csproj
```

Очікується, що тести перевірять HTTP `201`, поля відповіді, виправлені дату та пріоритет, появу запису в `GET /tasks` і HTTP `422` для пробільного тексту. Перший запуск може завантажити NuGet-пакети; після відновлення тестовий код не звертається до мережі.

Запустіть API в окремому терміналі (вікно 2):

```powershell
dotnet run --project .\TaskTracker.Api\TaskTracker.Api.csproj -- --urls http://127.0.0.1:5080
```

У третьому PowerShell-вікні (вікно 3, вікно 1 лишається для Codex CLI) надішліть приклад і перегляньте список:

```powershell
$body = @{ text = "Підготувати звіт до п'ятниці, не горить" } | ConvertTo-Json
$created = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:5080/tasks/parse -ContentType "application/json" -Body $body
$created | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Get -Uri http://127.0.0.1:5080/tasks | ConvertTo-Json -Depth 5
```

Для цієї фрази з фіксованою датою `2026-10-12` очікуйте дедлайн `2026-10-16` і пріоритет `low`; GET показує один збережений запис. Початковий місток для фрази «Підготувати звіт на наступний понеділок» помилково обирає сьогодні, `2026-10-12`: це навмисний дефект правила «строго наступний день», який далі виявимо незалежним тестом. Зупиніть сервер `Ctrl+C` перед зміною коду.

## 3. Прохід із Codex

Увійдіть у Codex CLI командою `codex`, відкривши його з `$Work`. Переконайтеся, що Codex бачить `SPEC.md`, проєкт API й тести. Інструкція встановлення та входу: [Codex CLI](https://learn.chatgpt.com/docs/codex/cli).

### Специфікація (specification) → технічний план

Попросіть Codex прочитати `SPEC.md`, `Program.cs`, `Contracts.cs`, `TaskPolicy.cs` і тести. Попросіть зіставити кожну вимогу з кодом та перевіркою, вказати непокриті випадки й запропонувати короткий план; поки що не змінювати файли.

Текст для поля вводу Codex CLI:

```text
Прочитай SPEC.md, TaskTracker.Api/Program.cs, TaskTracker.Api/Contracts.cs, TaskTracker.Api/TaskPolicy.cs і TaskTracker.Api.Tests/ParseTaskTests.cs. Для кожної вимоги SPEC.md назви файл і наявну перевірку. Вкажи непокриті вимоги, особливо семантику «на наступний <день тижня>». Запропонуй план із максимум трьох кроків. Поки що не змінюй жодного файла й не запускай команд.
```

Перевірте, що план помічає щонайменше такі межі: текст перевіряється до виклику заглушки; дата походить від `IClock`; результат парсера нормалізується до збереження; HTTP-відповідь і `GET /tasks` узгоджені.

### Незалежний тест → реалізація та перегляд коду (code review)

Візьміть непокритий критерій зі `SPEC.md`: `на наступний понеділок` відносно `2026-10-12` має дати `2026-10-19`. Попросіть Codex спершу додати інтеграційний тест у `TaskTracker.Api.Tests/ParseTaskTests.cs`, не змінюючи production-код. Запустіть лише новий тест і подивіться, чи виявив він крайовий випадок. Потім попросіть Codex змінити `TaskPolicy` мінімально, щоб строго наступний день не міг бути сьогоднішнім, і пояснити, де ця умова працює.

Запит для першого кроку вставте в поле Codex CLI у вікні 1:

```text
Прочитай SPEC.md, TaskTracker.Api/TaskPolicy.cs і TaskTracker.Api.Tests/ParseTaskTests.cs. Додай лише один інтеграційний тест `Next_weekday_strictly_after_today_returns_following_week` для фрази «Підготувати звіт на наступний понеділок»: за фіксованого сьогодні 2026-10-12 очікуваний due_date — 2026-10-19. Не змінюй production-код, залежності чи інші тести. Після зміни покажи diff і поясни, що саме має впасти на початковій реалізації. Не запускай команди: тест виконає розробник.
```

Після перегляду diff у вікні 3 виконайте:

```powershell
dotnet test .\TaskTracker.Api.Tests\TaskTracker.Api.Tests.csproj --filter FullyQualifiedName~Next_weekday
```

Далі вставте в поле Codex CLI:

```text
Зміни TaskPolicy так, щоб «на наступний <день тижня>» означало перший такий день строго після IClock.Today. Збережи семантику «до <дня тижня>» як найближчий день, включно із сьогоднішнім. Не змінюй HTTP-відповідь, заглушку, залежності чи інші вимоги SPEC.md. Не запускай команд. Покажи diff, поясни змінену умову й назви команди для сфокусованого та повного тесту.
```

Перевірте diff і зіставте змінену умову з `SPEC.md`. Не приймайте код лише тому, що Codex повідомив про зелені тести.

Після зміни запустіть спочатку цільовий, а тоді повний набір:

```powershell
dotnet test .\TaskTracker.Api.Tests\TaskTracker.Api.Tests.csproj --filter FullyQualifiedName~Next_weekday
dotnet test .\TaskTracker.Api.Tests\TaskTracker.Api.Tests.csproj
```

Потім самостійно перегляньте `git diff` і повторно перевірте вимоги `SPEC.md`. Приймайте зміну лише тоді, коли новий тест відрізняє очікуване правило від помилкової поведінки, а всі наявні тести проходять.

У вікні 2 повторно запустіть сервер тією самою командою `dotnet run` із розділу 2, щоб завантажити змінений код. У вікні 3 надішліть нову фразу:

```powershell
$nextBody = @{ text = "Підготувати звіт на наступний понеділок" } | ConvertTo-Json
$next = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:5080/tasks/parse -ContentType "application/json" -Body $nextBody
$next | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Get -Uri http://127.0.0.1:5080/tasks | ConvertTo-Json -Depth 5
```

Очікуйте `due_date: "2026-10-19"`. Сховище містка працює в пам’яті: після перезапуску GET показує лише новий запис. Для перевірки двох різних фраз у цьому самому процесі повторіть також перший POST із розділу 2; після нього GET має два записи з датами `2026-10-19` і `2026-10-16`.

### Докази (evidence) та вердикт (verdict)

У короткій нотатці зафіксуйте: що запропонував Codex, які файли змінив, які тести запускалися, що підтверджено відповіддю API та що цей місток не перевіряє. Зокрема, заглушка не дає висновку про якість живої мовної моделі; для цього призначені Python live eval і його окремий звіт.

## Типові збої

- `dotnet` не знайдено — встановіть .NET 10 SDK і відкрийте новий термінал.
- NuGet restore не проходить — перевірте мережу/джерело пакетів; після успішного restore повторіть `dotnet test`.
- Дата не `2026-10-16` або пріоритет не `low` — спершу порівняйте сирий об'єкт `DemoTaskParser` з результатом `TaskPolicy.Apply`.
- Тестова заглушка не підставилась — перевірте реєстрацію `ITaskParser` у `Program.cs` і `ConfigureTestServices` у тесті.
- Сервер працює, але запит не доходить — переконайтеся, що `dotnet run` ще активний і URL дорівнює `http://127.0.0.1:5080`.

## Офіційні довідки

- [Параметри й впровадження залежностей у Minimal API](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/minimal-apis/parameter-binding?view=aspnetcore-10.0)
- [Впровадження залежностей в ASP.NET Core](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/dependency-injection?view=aspnetcore-10.0)
- [Інтеграційні тести ASP.NET Core](https://learn.microsoft.com/en-us/aspnet/core/test/integration-tests?view=aspnetcore-10.0)
- [Команда `dotnet run`](https://learn.microsoft.com/en-us/dotnet/core/tools/dotnet-run)
