# Доступ до курсу та встановлення базового ПЗ

Ця інструкція допомагає підготувати обліковий запис, локальну копію навчального репозиторію та редактор коду. Вона **не замінює** [інструкцію з розгортання навчального середовища](environment-setup.md): після завершення всіх кроків нижче відкрийте її та встановіть `uv`, зафіксовану курсом версію Python, залежності, JupyterLab і локальний `.env`.

> Не надсилайте викладачу пароль, код двофакторної автентифікації, API-ключі чи файл `.env`. Для надання доступу потрібен лише ваш GitHub username.

## 1. Створіть обліковий запис GitHub

1. Відкрийте [реєстрацію GitHub](https://github.com/signup) і створіть **особистий** обліковий запис.
2. Підтвердьте електронну пошту. Без підтвердженої адреси GitHub обмежує частину базових дій.
3. Запишіть свій username: це коротке ім’я після `github.com/` у посиланні на ваш профіль, наприклад `github.com/ivan-petrenko` → username `ivan-petrenko`.
4. Увімкніть [двофакторну автентифікацію (2FA)](https://docs.github.com/en/authentication/securing-your-account-with-two-factor-authentication-2fa/configuring-two-factor-authentication) у налаштуваннях GitHub.

## 2. Передайте username викладачу

Надішліть викладачу **лише** свій GitHub username та дочекайтеся запрошення до приватного навчального репозиторію. Прийміть запрошення у GitHub або з листа. Якщо репозиторій не відкривається після прийняття, перевірте, чи увійшли ви саме в потрібний обліковий запис.

## 3. Створіть fork після отримання доступу

Fork — це ваша серверна копія навчального репозиторію. Вона потрібна, щоб ваші commits не змінювали оригінал викладача.

1. Відкрийте наданий викладачем репозиторій у браузері.
2. Натисніть **Fork** → оберіть свій особистий обліковий запис → **Create fork**.
3. Переконайтеся, що адреса відкритого репозиторію має вигляд `github.com/<ваш-username>/<назва-репозиторію>`.

Якщо кнопки **Fork** немає або GitHub повідомляє, що fork заборонений для цього приватного репозиторію, не створюйте вручну «схожий» порожній репозиторій. Повідомте викладача: для цього курсу потрібні правильні права або інший маршрут доступу.

Довідка: [GitHub — Fork a repository](https://docs.github.com/en/pull-requests/how-tos/work-with-forks/fork-a-repo).

## 4. Установіть Git

Git зберігає історію змін і дає змогу синхронізувати локальну папку з GitHub.

- **Windows:** завантажте [Git for Windows](https://git-scm.com/download/win). Під час інсталяції залиште стандартні параметри; після завершення закрийте й знову відкрийте PowerShell.
- **macOS:** відкрийте Terminal і виконайте `xcode-select --install`, потім завершіть інсталяцію Command Line Tools.
- **Ubuntu/Debian Linux:** у Terminal виконайте `sudo apt update` та `sudo apt install -y git`.

Перевірка для всіх систем:

```text
git --version
```

Команда має вивести номер версії. Якщо система повідомляє, що `git` не знайдено, відкрийте нове вікно Terminal/PowerShell і повторіть перевірку.

## 5. За бажанням установіть GitHub Desktop

[GitHub Desktop](https://desktop.github.com/download/) — графічний застосунок для clone, перегляду змін, commit, push і pull. Він не замінює Git: Git має залишатися встановленим, бо частина команд курсу виконується у terminal.

1. Завантажте версію для Windows або macOS та встановіть її.
2. Запустіть застосунок і увійдіть у той самий GitHub-акаунт.
3. Linux офіційно не підтримується GitHub Desktop; використовуйте Git у terminal та VS Code.

GitHub Desktop є необов’язковим: якщо ви впевнено працюєте з командами Git, переходьте до наступного кроку.

## 6. Клонуйте власний fork локально

Клон — це робоча папка на вашому комп’ютері. Клонуйте саме **свій fork**, а не репозиторій викладача.

### Варіант A — через GitHub Desktop

1. Відкрийте **File → Clone repository**.
2. На вкладці **GitHub.com** оберіть свій fork або на вкладці **URL** вставте HTTPS-адресу свого fork.
3. У полі **Local Path** оберіть робочу папку без синхронізації хмарним сервісом, наприклад `Documents/Code`.
4. Натисніть **Clone**.
5. У GitHub Desktop натисніть **Repository → Open in Visual Studio Code** після встановлення VS Code.

Довідка: [GitHub — cloning in GitHub Desktop](https://docs.github.com/en/desktop/adding-and-cloning-repositories/cloning-and-forking-repositories-from-github-desktop).

### Варіант B — через terminal

1. На сторінці **вашого** fork натисніть **Code → HTTPS** і скопіюйте адресу.
2. У PowerShell, Terminal або Git Bash перейдіть до папки для проєктів і виконайте:

   ```text
   git clone <HTTPS-АДРЕСА-ВАШОГО-FORK>
   cd <назва-папки-репозиторію>
   git remote -v
   ```

3. У результаті `git remote -v` адреса `origin` має містити ваш GitHub username. Якщо бачите адресу викладача, зупиніться й виправте clone до початку роботи.

Не зберігайте проєкт у тимчасовій папці, на робочому столі з автоматичним очищенням або в шляху з незрозумілими правами доступу.

## 7. Установіть Visual Studio Code

1. Завантажте [Visual Studio Code](https://code.visualstudio.com/download) для своєї операційної системи та встановіть його.
2. Відкрийте VS Code.
3. Оберіть **File → Open Folder…** та вкажіть папку, створену під час clone. Відкривайте саме папку репозиторію, а не окремий notebook чи файл.
4. Якщо VS Code запитає, чи довіряєте ви авторам папки, оберіть **Yes, I trust the authors** лише для власного fork курсу.

## 8. Установіть Python

1. Завантажте актуальний інсталятор з [python.org/downloads](https://www.python.org/downloads/).
2. У Windows під час інсталяції позначте **Add Python to PATH**. У macOS/Linux використовуйте системний інсталятор або пакетний менеджер відповідно до вашої системи.
3. Відкрийте нове вікно terminal і перевірте:

   ```text
   python --version
   ```

Для Windows, де ця команда не спрацювала, перевірте також `py --version`. Не створюйте вручну `.venv` і не встановлюйте пакети `pip` до виконання наступної інструкції: курс керує точною версією Python і залежностями через `uv`.

## 9. Додайте розширення до VS Code

У VS Code відкрийте панель **Extensions** (`Ctrl+Shift+X` у Windows/Linux, `⌘⇧X` у macOS), знайдіть назву розширення, перевірте publisher і натисніть **Install**.

| Призначення | Розширення | Publisher | Що дає |
|---|---|---|---|
| GitHub у редакторі | [GitHub Pull Requests](https://marketplace.visualstudio.com/items?itemName=GitHub.vscode-pull-request-github) | GitHub | Перегляд pull requests та issues; для базових commit/push усе одно працює вбудований Source Control. |
| Python | [Python](https://marketplace.visualstudio.com/items?itemName=ms-python.python) | Microsoft | Вибір interpreter, запуск і налагодження Python. |
| Підказки та перевірка Python | [Pylance](https://marketplace.visualstudio.com/items?itemName=ms-python.vscode-pylance) | Microsoft | Автодоповнення, навігація та діагностика коду. |
| Робота з notebooks | [Jupyter](https://marketplace.visualstudio.com/items?itemName=ms-toolsai.jupyter) | Microsoft | Відкриття й запуск `.ipynb` у VS Code. |
| Зручності для Markdown | [Markdown All in One](https://marketplace.visualstudio.com/items?itemName=yzhang.markdown-all-in-one) | Yu Zhang | Гарячі клавіші, зміст і допомога з Markdown. |

**Markdown Preview** уже вбудований у VS Code, тому окреме розширення для простого перегляду Markdown не потрібне. Відкрийте `.md` файл і натисніть кнопку **Open Preview** у правому верхньому куті або `Ctrl+Shift+V` / `⌘⇧V`. [Офіційна довідка Markdown у VS Code](https://code.visualstudio.com/docs/languages/markdown).

## 10. Перейдіть до розгортання навчального середовища

Переконайтеся, що папка вашого fork відкрита у VS Code, а Git і Python видно в новому terminal. Далі виконайте [інструкцію з розгортання навчального середовища](environment-setup.md) **з кореня клонованого репозиторію**.

Після її завершення перевірте результат у VS Code:

1. Відкрийте будь-який навчальний notebook.
2. У правому верхньому куті виберіть kernel **Python (AI Agents Course)**.
3. Запустіть першу Markdown або code cell відповідно до інструкції конкретної теми.
4. Перед першим commit виконайте `git status --short`. Файл `.env` не повинен відображатися у виводі.

## Короткий контрольний список

- [ ] Є підтверджений особистий GitHub-акаунт, а викладачу передано лише username.
- [ ] Доступ до навчального репозиторію прийнято, а власний fork створено.
- [ ] Git установлено й `git --version` працює.
- [ ] Власний fork клоновано локально; `origin` указує на ваш GitHub username.
- [ ] Встановлено VS Code, Python та потрібні розширення.
- [ ] Проєкт відкрито як папку у VS Code.
- [ ] Далі виконано окрему інструкцію з розгортання середовища.

Якщо застрягли, надішліть викладачу screenshot повідомлення про помилку, назву операційної системи, виконану команду та її повний вихід. Не надсилайте `.env`, токени, паролі або API-ключі.
