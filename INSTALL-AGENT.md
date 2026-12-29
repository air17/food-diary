# Задание агенту: установить «Порцию» на Ubuntu

**Результат:** владелец входит на свой закрытый HTTPS-сайт с телефона и компьютера, вводит фразу в поле приложения, бэкенд обращается к уже авторизованному серверному Codex; история и каталог живут на сервере независимо от обновлений кода. Никаких внешних API-ключей для модели.

## 0. Сначала, ничего не меняя

1. Работаем на **назначенном владельцем** Ubuntu-сервере с systemd. Уточни адрес только если его нельзя определить из проекта. Нужен **новый согласованный домен/поддомен** с DNS на этот сервер и свободный локальный порт (по умолчанию 8765). Не занимай чужой домен, не переустанавливай существующий reverse proxy и не меняй Andén или другие приложения.
2. Найди **существующего непривилегированного Unix-пользователя**, у которого есть Codex с подпиской. Под ним проверь `command -v codex`, `codex --version`, `codex login status` (должен быть ChatGPT, не API key). Узнай только путь к бинарнику и CODEX_HOME, если он нестандартный. **Не показывай, не копируй, не архивируй и не разбирай `auth.json`.** Если логин только под root — остановись и попроси владельца авторизовать CLI под отдельной непривилегированной учёткой; никаких обходов или fallback-провайдеров.
3. Проверь Ubuntu 24.04+ с Python ≥3.12, `python3-venv`, `curl`, `flock`, `ss`, `runuser`, Bash и рабочий systemd. Недостающие штатные пакеты поставь обычным apt после проверки плана. Python-зависимости устанавливаются в release-venv, не в систему. Для Codex, установленного через nvm/npm, бинарник и совместимый Node должны быть доступны выбранному пользователю; bootstrap добавит директорию Codex в PATH.
4. Допуск к установке означает установку только этого сервиса: отдельные users, каталоги, systemd units и отдельный vhost. Никогда не публикуй исходные чаты, приватный JSON, SQLite, бэкапы, пароли, GitHub токен и ключ подписи Android. Если проекту не предоставлен GitHub-доступ, сайт можно поставить из архива, а CD включить позже.

## 1. Исходники и CI

Из распакованного **архива исходников**, в новом чистом каталоге. Убедись, что в нём README, tests/, portion/, deploy/, android/, .github/workflows/, но **нет личного JSON, чатов, .env, SQLite, APK и секретов**. Репозиторий air17/food-diary публичный только для исходников. Сначала проверь URL, владельца и содержимое. Не перезаписывай чужую историю, не используй force push. В новом пустом каталоге при наличии авторизованного GitHub CLI:

```bash
git init -b main
git status --short --untracked-files=all
# После просмотра только исходников (не выполнять в каталоге, содержащем частный пакет):
git add .github .gitattributes .gitignore README.md INSTALL-AGENT.md docs portion tests tools deploy android package.json pyproject.toml requirements*.txt
git diff --cached --stat
git commit -m "Add private nutrition diary, Ubuntu deployment and Health Connect companion"
git remote add origin https://github.com/air17/food-diary.git
git push -u origin main
gh repo view air17/food-diary --json visibility
gh run list --repo air17/food-diary --workflow ci.yml --branch main --event push
# Найди run именно для локального SHA и дождись success: gh run watch RUN_ID --exit-status
```

Если origin уже настроен на подтверждённый пустой репозиторий, отправь `main` обычным push. Если код уже опубликован, клонируй его вместо создания нового репозитория и проверь CI опубликованного SHA. Упаковка/тесты сборки Android живут отдельно; ключ выпуска никогда не попадает в Git. Код **не** содержит персональных записей; лежащая рядом частная выгрузка не нужна для CI.

## 2. Установить и проверить

Из чистого релиза, после зелёных тестов либо после локального воспроизведения CI при установке из архива:

```bash
sudo bash deploy/install.sh --origin https://food.example.invalid \
  --codex-user USER_WITH_CODEX --codex-bin /absolute/path/to/codex \
  --port 8765 --repo air17/food-diary
cd /opt/portion/current
sudo -u portion env PORTION_DATA=/var/lib/portion .venv/bin/python -m portion.admin password
sudo systemctl is-active portion-web portion-codex
curl -fsS -H 'Host: food.example.invalid' http://127.0.0.1:8765/healthz
```

Замени все параметры примера на реальные проверенные значения. Пароль (12+ символов) вводится **интерактивно**, не передаётся через Git, чат или командную строку. Первичный установщик только для чистого сервера; при обнаружении существующей установки/данных остановится. Запись без публичной регистрации. При смене пароля старые сессии прекращаются.

Для HTTPS добавь **только нужный** vhost к существующему Caddy/Nginx с TLS и проксированием на loopback (пример в deploy/Caddyfile.example). Сохрани исходный Host. Проверь конфиг proxy перед reload, не заменяй файл других приложений, не открывай порт 8765 наружу. При внутреннем DNS/VPN не меняй доступность для других пользователей.

```bash
sudo -u portion env PORTION_DATA=/var/lib/portion .venv/bin/python -m portion.probe
# Отдельный синтетический тест через фактическую подписку потребляет один запрос:
sudo -u portion env PORTION_DATA=/var/lib/portion .venv/bin/python -m portion.probe --live
```

Первая команда проверяет реальный Unix-сокет, ChatGPT-вход и изоляцию, **без** генерации. Вторая использует только слово-проверку, не записи владельца. Если CLI не подтверждает безопасный режим, не ослабляй sandbox: предложи обновить CLI, сохрани ручной ввод и объясни ошибку. Не запрашивай у владельца токены подписки. При нестандартном пути Codex `--codex-home /absolute/path`; явно выбрать доступную модель можно в `/etc/portion/codex.env` через `PORTION_CODEX_MODEL` и перезапуск только `portion-codex`. UI не принимает произвольные команды. Сбой сети/лимит не создаёт фиктивную запись.

### Вход без пароля

Вместо команды `password` на новой установке выпусти отдельную ссылку для каждого браузера:

```bash
cd /opt/portion/current
sudo -u portion env PORTION_DATA=/var/lib/portion PORTION_ORIGIN=https://food.example.invalid .venv/bin/python -m portion.admin invite
```

Укажи реальный origin. Ссылка секретная, действует час до первого подтверждения. Открой её в целевом браузере и нажми «Сохранить ключ». Браузер получает отдельный ключ в Secure HttpOnly cookie на 365 дней. Выход отзывает его, очистка cookies удаляет локальную копию. `portion.admin revoke-all` отзывает все сеансы и неиспользованные ссылки. Уже настроенный пароль остаётся доступен.

## 3. Перенести личный пакет отдельно

Перенеси **только приватный пакет дневника** по уже разрешённому защищённому каналу (например SFTP/SCP через доступ владельца), не GitHub, CI, issues или публичная ссылка. Расположи копию в `/var/lib/portion/imports/` (владелец `portion:portion`, каталог 0700, файл 0600). Полный ChatGPT account export серверу не нужен. Если источник недоступен, не придумывай дневники.

```bash
cd /opt/portion/current
sudo install -d -o portion -g portion -m 0700 /var/lib/portion/imports
# Использовать ТОЛЬКО подтверждённый владельцем частный файл из входящей папки:
sudo install -o portion -g portion -m 0600 /private/incoming/portion-private.json /var/lib/portion/imports/diary.json
sudo -u portion env PORTION_DATA=/var/lib/portion .venv/bin/python -m portion.admin import /var/lib/portion/imports/diary.json
sudo -u portion env PORTION_DATA=/var/lib/portion .venv/bin/python -m portion.admin import /var/lib/portion/imports/diary.json --apply
sudo -u portion env PORTION_DATA=/var/lib/portion .venv/bin/python -m portion.admin import /var/lib/portion/imports/diary.json
sudo -u portion env PORTION_DATA=/var/lib/portion .venv/bin/python -m portion.admin check
```

Сверь counts: при контрольном повторе ноль новых записей, итоги не прибавились дважды. Не показывай в отчёте сырой текст. Спорные фрагменты: «История → Сверка импорта». Подробнее в docs/TRANSFER.md.

## 4. Автоматические обновления: таймер и необязательный сигнал после CI

По умолчанию GitHub Actions не входит на сервер. Серверный таймер сам проверяет **последний SHA main и успешный push CI этого же SHA** каждые ~10 минут. Если CI идёт, упал или GitHub недоступен, рабочая версия не меняется. Никаких self-hosted GitHub runners на рабочем сервере.

1. Установщик уже положил `portion-update.timer/service` и `portion-activate.service`, но не включает таймер без доступа к репозиторию. Проверь `PORTION_REPOSITORY=air17/food-diary` в `/etc/portion/deploy.env`.
2. Для публичного репозитория код и статусы CI можно получать без токена. Если REST API ограничивает запросы или репозиторий станет приватным, используй отдельный **read-only** fine-grained GitHub token только для этого репозитория (Contents: read, Actions: read, Metadata: read). Положи через защищённый ввод в `/etc/portion/repo-token`, владелец `root:portion-deploy`, mode 0640. Не используй токен с write/admin и не показывай его. До доступности repo/прав таймер оставь выключенным.
3. `sudo systemctl start portion-update.service`; проверь результат `sudo journalctl -u portion-update -u portion-activate -n 25 --no-pager` и `readlink -f /opt/portion/current`. После успешной проверки `sudo systemctl enable --now portion-update.timer`.
4. Обновляющий процесс отдельно от веба и Codex. Новый release собирается в отдельной директории, проверяет зависимости/пустую схему; активация под lock закрывает сайт на короткое обслуживание, останавливает писателя, делает SQLite-backup, атомарно переключает symlink, проверяет `/healthz` и socket worker. При неуспехе возвращает предыдущее дерево и защищённую резервную копию; неисправный SHA не пробуется снова без решения оператора. При неудаче самого отката остаётся режим обслуживания, исходные данные сохранены. Изменения инфраструктурных root-owned скриптов/юнитов не устанавливаются автоматически из Git: агент отдельно сравнивает и подтверждает их обновление.

**Чтобы не ждать таймера:** на уже работающем сервере один раз включи [ограниченный сигнал после CI](docs/CI-WAKE.md). Новый ключ может только разбудить этот же updater и проверить активный SHA; он не разрешает общий shell или доступ к дневнику. Штатный таймер остаётся резервом. Не запускай установку приложения повторно.

## 5. Резервные копии, восстановление и сдача

- `/var/lib/portion/diary.sqlite3`, конфиг `/etc/portion/` и существующий Codex home **отдельны** от `/opt/portion/releases`. База работает в WAL; не копировать один SQLite-файл у работающего процесса. `sudo systemctl start portion-backup.service` применяет штатный SQLite backup API + integrity_check. Таймер оставляет последние 14 ежедневных копий. Предимпортные/предрелизные хранятся отдельно и автоматически не чистятся; наблюдай диск. Эти копии на том же сервере не защищают от потери диска: настрой шифрованную внешнюю копию только в место, одобренное владельцем.
- Проверка восстановления безопасно: во временном закрытом каталоге скопировать **согласованную backup-копию** как `diary.sqlite3`, назначить владельца portion и mode 0600, запустить `PORTION_DATA=<каталог> .venv/bin/python -m portion.admin check`, сопоставить счётчики без чтения записей в чат. Работающую БД ради проверки не перезаписывать.
- Экстренный ручной откат: остановить update timer и, если включён, portion-ci-wake.path, дождаться завершения текущего обновления, установить gate `/run/portion-maintenance`, остановить **только portion-web**, сделать/сохранить текущий backup. Сверить нужный SHA/backup. Вернуть symlink на известный release. Если несовместима схема, попросить подтверждение владельца на восстановление конкретной копии и оценить записи после неё. Только затем использовать root-owned `recover.py` под `portion`. После `/healthz`, `portion.admin check` и проверки источников снять gate и вернуть таймер. Никогда не удаляй файлы SQLite при запущенном вебе.
- В браузере проверь на телефоне/десктопе форму → один **оговорённый тестовый** приём пищи → правильные нутриенты → коррекция → отмена, без реального изменения истории. Предпочтительно в временной БД или исправить тестовые записи после. Проверь отказ в доступе без логина, экран истории и импортированные даты. В Android отдельно выполнить сценарий из android/README.md, включая обновление/удаление собственной записи. Не подтверждай фактическое отображение в Samsung Health или Google Health до испытания на телефоне.
- Передай владельцу HTTPS-адрес, состояние CI/CD, счётчики импорта, результат последних backup/restore-проверок и фактического Codex-теста. Не публикуй пароль, health token, приватные данные или содержимое логов с личной информацией.

### Приём фото этикеток
Для `POST /api/labels/recognize` разреши в reverse proxy тело до **17 MiB** (12 MiB исходного изображения в JSON/base64) и тайм-аут ответа не меньше **120 секунд**. В Nginx добавляй параметры `client_max_body_size 17m;`, `proxy_read_timeout 120s;` и `proxy_request_buffering off;` внутри **только** location этого маршрута, сохранив proxy_pass, Host и TLS остального vhost. Не записывай тела запросов и ответов в диагностические логи прокси. Не увеличивай лимит всех API. Caddy с обычным reverse_proxy передаёт поток; если уже есть глобальный маленький лимит — скорректируй только этот маршрут. Проверь распознавание на синтетической этикетке на реальной модели с поддержкой изображений; авторизованный сервер должен поддерживать `turn/start` с `input: [{type:"text",…},{type:"image",url:"data:image/jpeg;base64,…"}]`. Права на каталоги Codex/дневника расширять не требуется.
