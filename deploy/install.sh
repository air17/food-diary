#!/usr/bin/env bash
# Initial installation ONLY on the selected Ubuntu server. Does not touch existing vhosts/firewall or upload user data.
set -Eeuo pipefail
usage(){ echo "sudo bash deploy/install.sh --origin https://food.example --codex-user USER --codex-bin /absolute/bin/codex [--codex-home ABS] [--port 8765] [--repo owner/repo]"; }
origin= cu= cb= ch= repo= port=8765
while (($#)); do case "$1" in
  --origin) origin=$2;shift 2;; --codex-user) cu=$2;shift 2;; --codex-bin) cb=$2;shift 2;;
  --codex-home) ch=$2;shift 2;; --port) port=$2;shift 2;; --repo) repo=$2;shift 2;; --help|-h)usage;exit 0;; *)usage;exit 2;; esac; done
[[ $(id -u) == 0 ]] || { echo 'Initial installation requires sudo'; exit 2; }
src=$(cd "$(dirname "$0")/.." && pwd)
[[ -r $src/portion/app.py && -r $src/requirements.txt ]]
[[ $origin =~ ^https://[a-zA-Z0-9]([a-zA-Z0-9.-]*[a-zA-Z0-9])?(:[0-9]{1,5})?$ ]] || { echo 'Use a bare HTTPS origin owned by you'; exit 2; }
[[ $cu =~ ^[a-z_][a-z0-9_-]*$ && $cu != root && $(id -u "$cu") != 0 ]]
[[ $cb =~ ^/[a-zA-Z0-9./_-]+$ && -x $cb ]]
[[ $port =~ ^[0-9]{2,5}$ ]] && ((10#$port>=1024 && 10#$port<=65535))
[[ -z $repo || $repo =~ ^[a-zA-Z0-9.-]+/[a-zA-Z0-9._-]+$ ]]
home=$(getent passwd "$cu" | cut -d: -f6);ch=${ch:-$home/.codex}
[[ $home =~ ^/[a-zA-Z0-9._/-]+$ && $ch =~ ^/[a-zA-Z0-9._/-]+$ && -d $ch && $ch != / && $ch != "$home" && ! -L $ch ]]
for pr in python3 systemctl curl flock ss getent install runuser; do command -v "$pr" >/dev/null || { echo "Missing prerequisite: $pr"; exit 1; };done
python3 -c 'import sys,venv;assert sys.version_info>=(3,12),"Ubuntu 24.04+ and Python 3.12+ required"'
[[ ! -e /opt/portion && ! -e /etc/portion && ! -e /var/lib/portion && ! -e /var/lib/portion-deploy && ! -e /usr/local/lib/portion ]] || { echo 'Existing Portion installation/data detected; use the upgrade runbook, not bootstrap.'; exit 1; }
if getent passwd portion >/dev/null || getent passwd portion-deploy >/dev/null || getent group portion-bridge >/dev/null; then echo 'Existing service identity: inspect first.';exit 1;fi
for svc in portion-web portion-codex portion-update portion-activate portion-backup; do [[ ! -e /etc/systemd/system/"$svc.service" ]] || { echo "Existing unit $svc";exit 1; }; done
if [[ -n $(ss -H -ltn "sport = :$port") ]]; then echo "Loopback port $port already occupied; pass --port"; exit 1; fi
nodepath=$(dirname -- "$cb"):/usr/local/bin:/usr/bin:/bin
if ! runuser -u "$cu" -- env HOME="$home" CODEX_HOME="$ch" PATH="$nodepath" "$cb" --version >/dev/null; then echo "Codex executable is unavailable for selected identity";exit 1; fi
groupadd --system portion-bridge
useradd --system --user-group --groups portion-bridge --home-dir /var/lib/portion --shell /usr/sbin/nologin portion
useradd --system --user-group --home-dir /var/lib/portion-deploy --shell /usr/sbin/nologin portion-deploy
install -d -o root -g root -m 0755 /opt/portion /usr/local/lib/portion /etc/portion
install -d -o portion-deploy -g portion-deploy -m 0755 /opt/portion/releases
install -d -o portion-deploy -g portion-deploy -m 0700 /var/lib/portion-deploy
install -d -o portion -g portion -m 0700 /var/lib/portion
install -d -o root -g root -m 0700 /var/lib/portion-release-state
oldrev=''
if [[ $(git -C "$src" rev-parse --show-toplevel 2>/dev/null || true) == "$src" ]]; then oldrev=$(git -C "$src" rev-parse --verify HEAD 2>/dev/null || true);fi
if ! [[ $oldrev =~ ^[0-9a-f]{40}$ ]]; then oldrev=initial-$(date -u +%Y%m%dT%H%M%SZ); fi
dest=/opt/portion/releases/$oldrev
install -d -o portion-deploy -g portion-deploy -m 0755 "$dest"
# Transfer only app runtime files — never .git, local databases, configs, account exports, build or credentials.
python3 - "$src" "$dest" <<'PY'
from pathlib import Path
import shutil,sys
src,dst=map(Path,sys.argv[1:])
files=[src/'requirements.txt',*(p for p in (src/'portion').rglob('*') if p.is_file() and p.suffix in ('.py','.html','.css','.js','.svg'))]
for p in files:
    if p.is_symlink() or not p.resolve().is_relative_to(src.resolve()):raise SystemExit('Refusing symlink')
    target=dst/p.relative_to(src);target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,target)
PY
chown -R portion-deploy:portion-deploy "$dest"
for helper in build-release.sh fetch-release.py activate-release.sh recover.py; do install -o root -g root -m 0755 "$src/deploy/$helper" "/usr/local/lib/portion/$helper"; done
runuser -u portion-deploy -- /usr/local/lib/portion/build-release.sh "$dest"
ln -s -- "$dest" /opt/portion/current
printf 'PORTION_ORIGIN=%s\nPORTION_PORT=%s\nPORTION_DATA=/var/lib/portion\nPORTION_SOCKET=/run/portion-codex/worker.sock\n' "$origin" "$port" >/etc/portion/web.env
printf 'HOME=%s\nCODEX_HOME=%s\nPATH=%s\nPORTION_CODEX_BIN=%s\nPORTION_SOCKET=/run/portion-codex/worker.sock\n' "$home" "$ch" "$nodepath" "$cb" >/etc/portion/codex.env
printf 'PORTION_REPOSITORY=%s\n' "$repo" >/etc/portion/deploy.env
chmod 0640 /etc/portion/*.env
for unit in portion-web.service portion-update.service portion-activate.service portion-backup.service portion-update.timer portion-backup.timer;do install -m 0644 "$src/deploy/$unit" "/etc/systemd/system/$unit";done
sed -e "s|@CODEX_USER@|$cu|g" -e "s|@CODEX_HOME@|$ch|g" "$src/deploy/portion-codex.service.in" >/etc/systemd/system/portion-codex.service
systemctl daemon-reload
systemctl enable --now portion-codex.service portion-web.service portion-backup.timer
echo 'Initial services installed. Set the private password locally, configure HTTPS and verify Codex before enabling the update timer. See INSTALL-AGENT.md.'
