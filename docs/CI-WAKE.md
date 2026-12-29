# Обновление сразу после зелёного CI

На уже установленной «Порции» это **однократная настройка Ubuntu и GitHub**. Не запускай `deploy/install.sh` повторно, не меняй SQLite, веб-приложение, Codex, домен, proxy или firewall. Пока настройка не закончена, основной `portion-update.timer` продолжает проверять обновления раз в 10 минут плюс случайная задержка до минуты.

**Что произойдёт.** После успешного **push**-запуска `ci.yml` для актуального `main` отдельный workflow `Notify Portion updater` пошлёт один сигнал. `portion-ci-wake.path` запустит тот же `portion-update.service`, что и таймер. Сервер сам сопоставит HEAD и успешный CI; защищённая активация, блокировка, резервные копии и откат не меняются. GitHub не выбирает SHA для установки. Через вторую фиксированную операцию `status` он получает только активный SHA после локального `/healthz` или `pending`. Успешная отправка сигнала **не** считается публикацией. Никакого публичного адреса статуса дневника не добавляется.

## 1. Подготовка

- Работай с независимой, проверенной копией исходников `https://github.com/air17/food-diary` на точном одобренном SHA из `main`; это не `/opt/portion/current` (в runtime специально нет инфраструктурных файлов). Сверь изменения в `deploy/enable-ci-wake.sh`, `deploy/ci-wake-shell.py`, `deploy/portion-ci-wake.sshd`, `deploy/portion-ci-wake.path`, `.github/workflows/wake.yml`. Не запускай скачанный скрипт через pipe в sudo.
- Убедись, что обычный механизм уже работает: `systemctl is-active portion-update.timer`, `systemctl is-enabled portion-update.timer`, `readlink -f /opt/portion/current`, последняя успешная проверка в `journalctl -u portion-update -u portion-activate`. Provisioning требует уже установленного штатного updater. При иной архитектуре сервера (свой таймер, другой пользователь, SSH/bastion только во внутренней сети) **остановись и сообщи точное различие**. Не открывай доступ только ради CI.
- Используй уже авторизованный `gh` с правами управления Actions secrets и variables **только** `air17/food-diary`, из доверенного терминала. Не отправляй ключ/токен/команды с их значениями в чат, Git, stdout или артефакты. Подтверди DNS-имя или IPv4 и внешний порт именно существующего SSH-сервера; не подставляй адрес Andén или адрес дневника наугад. Если вход через VPN и hosted runner туда не попадает, оставь таймер.
- Для первого запуска `PORTION_WAKE_ENABLED` не задан или равен `false`. **Если доступ уже настроен, не создавай новый ключ.** Для безопасного повторного применения см. ниже.

## 2. Подключить (из корня проверенного checkout)

Следующие блоки выполняются в **одном Bash-терминале** доверенного сервера. Для отдельной машины-администратора передай серверу только файл `.pub`, а публичный ключ хоста считай с его доверенной консоли. Временный приватный ключ сразу поступает в GitHub Secret, на сервере в конфигурации остаётся только публичная часть. Не используй существующий ключ администратора, ключ Andén или SSH deploy key репозитория.

```bash
set -euo pipefail
set +x
umask 077
repo=air17/food-diary
test "$(gh repo view "$repo" --json nameWithOwner -q .nameWithOwner)" = "$repo"
if sudo test -e /etc/portion/ci-wake.authorized_keys; then echo 'Ключ уже установлен: см. повторное применение.' >&2; exit 1; fi
# /dev/shm на Ubuntu — tmpfs. Здесь не сохраняется постоянная копия приватного ключа.
test "$(findmnt -no FSTYPE -T /dev/shm)" = tmpfs
tmp=$(mktemp -d /dev/shm/portion-wake.XXXXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
ssh-keygen -q -t ed25519 -N '' -C portion-ci-wake -f "$tmp/action"
sudo bash deploy/enable-ci-wake.sh "$tmp/action.pub"
```

Скрипт добавляет locked system user `portion-wake` (не `root`, не `portion`, не `portion-deploy`), его root-owned login handler, один ключ с `restrict,command=…`, отдельный `Match User portion-wake` и path unit. У этого ключа нет общего SSH shell, PTY, port forwarding, SFTP или доступа к приватной БД. Получить пароль, произвольный путь, передать SHA или выполнить команду на хосте нельзя. Скрипт проверяет `sshd -t`, фактический `sshd -T -C` и политику обычных пользователей до/после; для работающего ssh.service нужен только reload. Стандартная socket activation тоже поддерживается. Скрипт не снимает password lock, не меняет AllowUsers, PAM, порт или firewall.

**Проверить живой SSH до включения.** Получи значение `host` и `port` у оператора. Публичный host key берётся из фактически используемого файла Ed25519 на доверенной консоли этого сервера (ниже стандартный путь; если другой — проверь `sudo sshd -T | grep '^hostkey '`). Не доверяй результату первого `ssh-keyscan`: он сам не удостоверяет хост.

```bash
read -r -p 'Внешний SSH hostname или IPv4: ' host
read -r -p 'Внешний SSH порт [22]: ' port; port=${port:-22}
test -n "$host"
host_pub=$(sudo awk 'NR==1 {print $1" "$2}' /etc/ssh/ssh_host_ed25519_key.pub)
printf 'portion-ci-trusted %s\n' "$host_pub" > "$tmp/known_hosts"
ssh-keygen -lf "$tmp/known_hosts"  # сравни fingerprint с доверенной консолью
probe_host=$host; probe_port=$port
# При отсутствии NAT hairpin разрешено проверить вход через 127.0.0.1 и
# подтверждённый локальный sshd-порт. В GitHub ниже передаётся ВНЕШНИЙ адрес.
ssh_opts=(-F /dev/null -nT -i "$tmp/action" -l portion-wake -p "$probe_port"
  -o BatchMode=yes -o IdentitiesOnly=yes -o IdentityAgent=none -o ConnectTimeout=5
  -o ClearAllForwardings=yes -o StrictHostKeyChecking=yes -o HostKeyAlgorithms=ssh-ed25519
  -o UpdateHostKeys=no -o HostKeyAlias=portion-ci-trusted -o GlobalKnownHostsFile=/dev/null
  -o "UserKnownHostsFile=$tmp/known_hosts")
probe(){ ssh "${ssh_opts[@]}" -- "$probe_host" "$@"; }
live=$(readlink -f /opt/portion/current); expected=${live##*/}
[[ $expected =~ ^[0-9a-f]{40}$ && $(probe status) == "$expected" ]]
if probe unrelated || probe wake extra || probe; then echo 'Неожиданный допуск: НЕ активировать.' >&2; exit 1; fi
[[ $(probe wake) == queued ]]
sudo systemctl is-active --quiet portion-ci-wake.path
sudo systemctl is-active --quiet portion-update.timer
# Это реальный сигнал: может примениться только уже разрешённый зелёный main.
sudo journalctl -u portion-update -u portion-activate --since '3 minutes ago' --no-pager
```

Если SSH отказал из-за `AllowUsers`, `UsePAM`, другой схемы аутентификации или сети, **не** разрешай пароль, общий shell, выбор любого host key либо расширение прав других пользователей. Не выставляй `ENABLED=true`. Если первоначальный release не имеет SHA или деплой сейчас идёт, `pending` ожидаем: дождись штатной успешной активации и повтори сверку. Диагностируй на сервере без секретов.

Только после положительной **и** отрицательной проверок:

```bash
gh secret set PORTION_WAKE_PRIVATE_KEY -R "$repo" < "$tmp/action"
printf '%s' "$host"     | gh secret set PORTION_WAKE_HOST -R "$repo"
printf '%s' "$port"     | gh secret set PORTION_WAKE_PORT -R "$repo"
printf '%s' "$host_pub" | gh secret set PORTION_WAKE_HOST_KEY -R "$repo"
gh variable set PORTION_WAKE_ENABLED -R "$repo" --body true  # последним
rm -rf -- "$tmp"; trap - EXIT
```

## 3. Проверка, повторное применение и отключение

Для приёмки без пустого коммита перезапусти именно **существующий успешный push-CI текущего main**, уже после настройки secrets и включения переменной. Не используй `gh workflow run`: `workflow_dispatch` и PR намеренно не публикуют.

```bash
repo=air17/food-diary
sha=$(gh api "repos/$repo/commits/main" --jq .sha)
run=$(gh run list -R "$repo" --workflow ci.yml --branch main --event push --commit "$sha" \
  --status success --limit 1 --json databaseId --jq '.[0].databaseId // empty')
[[ $sha =~ ^[0-9a-f]{40}$ && $run =~ ^[0-9]+$ ]]
since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
gh run rerun "$run" -R "$repo"
gh run watch "$run" -R "$repo" --exit-status
# Отдельный workflow появится вскоре после завершения CI:
gh run list -R "$repo" --workflow wake.yml --event workflow_run --commit "$sha" \
  --created ">=$since" --limit 5 --json databaseId,status,conclusion,url
```

Дождись именно нового [запуска уведомления](https://github.com/air17/food-diary/actions/workflows/wake.yml); если в первые секунды список пуст, повтори последний `gh run list`, а не CI. Если в репозитории нет права на rerun, используй следующий обычный зелёный push и не заявляй о приёмке заранее. Сверь сообщение с точным подтверждённым SHA, актуальный symlink, локальный `/healthz` и журнал `portion-update` / `portion-activate`. Нет подтверждения за 12 минут — отдельная ошибка уведомления, а не утверждение о деплое. Старый CI не блокируется и не отменяется; таймер продолжает работать, даже если SSH/Actions недоступны. Если main успел смениться, старый запуск завершается как superseded без заявления о публикации.

- **Повторный запуск**: исходный приватный ключ нельзя скачать из GitHub, и он не нужен для повторного применения серверной политики. Извлеки только уже установленный публичный ключ и подай его тому же скрипту:
  ```bash
  pub=$(mktemp); trap 'rm -f -- "$pub"' EXIT
  sudo awk '{print $2" "$3}' /etc/portion/ci-wake.authorized_keys >"$pub"
  sudo bash deploy/enable-ci-wake.sh "$pub"
  ```
  Тот же ключ разрешён; попытка молча заменить другой ключ, занять чужую учётную запись или обойти неподдерживаемую конфигурацию остановится. Специально для ротации: сначала выставить `PORTION_WAKE_ENABLED=false`, создать новый временный ключ, выполнить `--rotate-key NEW.pub`, повторить проверки и загрузку secrets, включить последним. Не оставляй старый ключ работающим параллельно.
- **Быстрое отключение без воздействия на дневник:** выставить `gh variable set PORTION_WAKE_ENABLED -R air17/food-diary --body false`, затем `sudo systemctl disable --now portion-ci-wake.path`. Чтобы немедленно отозвать ключ, убери **только** публичный файл `/etc/portion/ci-wake.authorized_keys` и удали `PORTION_WAKE_PRIVATE_KEY` из GitHub. Штатный таймер **оставь включённым**. При экстренном системном откате приложения, наоборот, временно останови оба триггера и дождись уже запущенных unit’ов до ручной операции.
- Если меняются внешний host key, адрес/порт SSH или локальный порт/Host для `/healthz`, повторно проверь серверную конфигурацию с доверенной консоли; пересоздай только изменившиеся параметры, не отключая проверку хоста. Не используй `StrictHostKeyChecking=no`.

Принципы механизмов: [GitHub: workflow_run](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run), [OpenSSH: ограничения authorized_keys](https://man.openbsd.org/sshd.8#AUTHORIZED_KEYS_FILE_FORMAT), [systemd.path](https://www.freedesktop.org/software/systemd/man/latest/systemd.path.html).
