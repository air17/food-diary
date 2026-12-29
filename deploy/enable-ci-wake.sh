#!/usr/bin/env bash
# Optional migration on an existing Ubuntu installation. No app, database, proxy,
# publisher, timer or general-login permissions are replaced by this script.
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077
fail(){ printf 'Stopped: %s\n' "$*" >&2; exit 1; }
[[ $(id -u) == 0 ]] || fail 'run with sudo on the existing Portion host'
rotate=false
if [[ ${1:-} == --rotate-key ]]; then rotate=true; shift; fi
[[ $# == 1 && -f $1 ]] || fail 'usage: sudo bash deploy/enable-ci-wake.sh [--rotate-key] PUBLIC_KEY.pub'
src=$(cd -- "$(dirname -- "$0")" && pwd)
state=/var/lib/portion-ci-wake
home=$state/home
login=/usr/local/lib/portion/ci-wake-shell.py
key=/etc/portion/ci-wake.authorized_keys
snippet=/etc/ssh/sshd_config.d/00-portion-ci-wake.conf
unit=/etc/systemd/system/portion-ci-wake.path
name=portion-wake
for d in /etc/portion /usr/local/lib/portion /etc/systemd/system /etc/ssh/sshd_config.d; do
  [[ -d $d && ! -L $d && $(stat -c %u "$d") == 0 ]] || fail "expected root-owned directory $d"
  (( (8#$(stat -c %a "$d") & 022) == 0 )) || fail "unsafe directory permissions: $d"
done
[[ -L /opt/portion/current && -r /etc/portion/web.env && -r /usr/local/lib/portion/fetch-release.py ]] || fail 'existing installation required'
systemctl is-enabled --quiet portion-update.timer && systemctl is-active --quiet portion-update.timer || fail 'verify and enable the original pull deployment timer first'
[[ $(systemctl show -p LoadState --value portion-update.service) == loaded ]] || fail 'missing original updater'
sshd -t || fail 'existing SSH configuration is already invalid'
systemctl is-active --quiet ssh.service || systemctl is-active --quiet ssh.socket || fail 'standard Ubuntu ssh service/socket required'
exec 9>/run/lock/portion-ci-wake-setup.lock
flock -n 9 || fail 'another wake setup is running'
tmp=$(mktemp -d /run/portion-ci-wake-setup.XXXXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
# Exactly one plain Ed25519 public key. A private key, certificate, options
# or extra line are not accepted. The comment is never installed.
mapfile -t pub < "$1"
(( ${#pub[@]} == 1 )) || fail 'expected a single PUBLIC key line'
read -r alg blob _ <<<"${pub[0]}"
[[ $alg == ssh-ed25519 && $blob =~ ^[A-Za-z0-9+/]{68}$ ]] || fail 'plain Ed25519 public key required'
printf '%s %s\n' "$alg" "$blob" > "$tmp/public"
ssh-keygen -l -f "$tmp/public" >/dev/null || fail 'invalid public key'
printf 'restrict,command="portion-ci-gate" %s %s\n' "$alg" "$blob" > "$tmp/authorized"

if [[ -e $state || -L $state ]]; then
  [[ ! -L $state && -d $state && $(stat -c '%u:%a' "$state") == 0:755 && ! -L $state/.managed && -f $state/.managed && $(stat -c '%u:%a' "$state/.managed") == 0:600 && $(cat "$state/.managed") == portion-ci-wake-v1 ]] || fail 'refusing unmanaged existing wake directory'
else
  for f in "$key" "$login" "$snippet" "$unit"; do [[ ! -e $f && ! -L $f ]] || fail "refusing existing file $f"; done
  if getent passwd "$name" >/dev/null || getent group "$name" >/dev/null; then fail 'refusing an existing unrelated account or group'; fi
  install -d -o root -g root -m 0755 "$state"
  printf '%s\n' portion-ci-wake-v1 > "$state/.managed"
fi
for f in "$key" "$login" "$snippet" "$unit"; do
  [[ ! -L $f && ( ! -e $f || ( -f $f && $(stat -c %u "$f") == 0 ) ) ]] || fail "unsafe managed path: $f"
done
if [[ -f $key ]] && ! cmp -s "$tmp/authorized" "$key" && ! $rotate; then fail 'another key is enrolled: use the same public key, or explicitly rotate it'; fi
# Only extract host and loopback port. Never source or export the web service environment.
python3 -I - /etc/portion/web.env "$tmp/health" <<'PY'
import json,re,sys
from pathlib import Path
lines=Path(sys.argv[1]).read_text().splitlines()
def get(key):
    found=[line.split('=',1)[1] for line in lines if line.startswith(key+'=')]
    if len(found)!=1: raise SystemExit('Missing or ambiguous web host/port; check local installation')
    return found[0]
origin=re.fullmatch(r"https://([a-zA-Z0-9][a-zA-Z0-9.-]*(?::[0-9]{1,5})?)",get('PORTION_ORIGIN'))
port=get('PORTION_PORT')
if not origin or not re.fullmatch(r'[0-9]{1,5}',port) or not 1024 <= int(port) <= 65535:
    raise SystemExit('Unsupported web host/port; no wake configuration installed')
Path(sys.argv[2]).write_text(json.dumps({'host':origin[1],'port':int(port)})+'\n')
PY
atomic_install(){ # source destination mode; all final files are root owned.
  local staging
  staging=$(mktemp "$(dirname -- "$2")/.portion-install.XXXXXXXX")
  install -o root -g root -m "$3" -- "$1" "$staging"
  mv -fT -- "$staging" "$2"
}
atomic_install "$src/ci-wake-shell.py" "$login" 0755
if ! getent passwd "$name" >/dev/null; then
  ! getent group "$name" >/dev/null || fail 'wake group exists without its managed user'
  useradd --system --user-group --no-create-home --home-dir "$home" --shell "$login" "$name"
fi
IFS=: read -r _ _ uid _ _ userhome shell < <(getent passwd "$name")
[[ $uid != 0 && $userhome == "$home" && $shell == "$login" && $(id -gn "$name") == "$name" && $(id -Gn "$name") == "$name" ]] || fail 'wake account differs; do not broaden its groups or shell'
[[ $(passwd -S "$name" | awk '{print $2}') == L ]] || fail 'wake account password must remain locked'
[[ ! -L $home && ( ! -e $home || ( -d $home && $(stat -c '%u:%a' "$home") == 0:755 ) ) ]] || fail 'unsafe wake home'
install -d -o root -g root -m 0755 "$home"
if [[ ! -e $state/request && ! -L $state/request ]]; then install -o root -g "$name" -m 0620 /dev/null "$state/request"; fi
[[ ! -L $state/request && -f $state/request && $(stat -c '%u:%G:%a' "$state/request") == "0:$name:620" ]] || fail 'unsafe wake signal file'
atomic_install "$tmp/health" "$state/health.json" 0644
atomic_install "$src/portion-ci-wake.path" "$unit" 0644

# Never leave a broken SSH drop-in. Existing sessions stay connected; reload,
# never restart SSH. Compare a non-wake account's effective policy before/after.
probe(){ sshd -T -C "user=$1,host=localhost,addr=127.0.0.1"; }
probe root > "$tmp/root-before"
operator=${SUDO_USER:-root}
probe "$operator" > "$tmp/operator-before"
changed=false
if ! cmp -s "$src/portion-ci-wake.sshd" "$snippet"; then
  [[ ! -f $snippet ]] || cp -p "$snippet" "$tmp/old-sshd"
  atomic_install "$src/portion-ci-wake.sshd" "$snippet" 0644
  changed=true
fi
valid_ssh(){
  local setting
  sshd -t && probe "$name" > "$tmp/effective" && probe root > "$tmp/root-after" && probe "$operator" > "$tmp/operator-after" || return 1
  cmp -s "$tmp/root-before" "$tmp/root-after" && cmp -s "$tmp/operator-before" "$tmp/operator-after" || return 1
  for setting in 'authenticationmethods publickey' 'pubkeyauthentication yes' 'pubkeyacceptedalgorithms ssh-ed25519' 'passwordauthentication no' 'kbdinteractiveauthentication no' 'permittty no' 'permittunnel no' 'permituserrc no' 'permituserenvironment no' 'disableforwarding yes' 'authorizedkeyscommand none' "authorizedkeysfile $key" 'forcecommand portion-ci-gate'; do
    grep -Fxq "$setting" "$tmp/effective" || return 1
  done
  # Do not let a client send interpreter/loader settings through a broad site-wide AcceptEnv.
  awk '$1=="acceptenv" {for (i=2; i<=NF; i++) if ($i !~ /^(LANG|LC_\*|LC_[A-Z0-9_]+|TERM|COLORTERM)$/) bad=1} END {exit bad?1:0}' "$tmp/effective"
}
restore_ssh(){
  if $changed; then
    if [[ -f $tmp/old-sshd ]]; then atomic_install "$tmp/old-sshd" "$snippet" 0644; else rm -f -- "$snippet"; fi
  fi
}
if ! valid_ssh; then restore_ssh; fail 'effective restrictions or SSH validation failed; original SSH configuration retained'; fi
if $changed && systemctl is-active --quiet ssh.service && ! systemctl reload ssh.service; then
  restore_ssh; systemctl reload ssh.service || true; fail 'SSH reload failed, restored previous drop-in'
fi
# Do not install the usable public key until confinement was validated.
atomic_install "$tmp/authorized" "$key" 0644
systemctl daemon-reload
systemctl enable --now portion-ci-wake.path
systemctl is-active --quiet portion-ci-wake.path && systemctl is-active --quiet portion-update.timer || fail 'verify path and fallback timer locally'
printf '%s\n' 'Wake path ready; fallback timer retained. No Portion release/data was changed by setup.'
