#!/usr/bin/env bash
# Run only on a fresh, disposable GitHub-hosted Ubuntu VM. Never on a real Portion host.
# Uses local-only OpenSSH/HTTP and synthetic keys; no production secret, SSH rule or diary.
set -Eeuo pipefail
umask 022
[[ $(id -u) == 0 && ${PORTION_EPHEMERAL_TEST:-} == yes && ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted && ${RUNNER_OS:-} == Linux && -d /home/runner/work ]] || { echo 'Disposable hosted VM required'; exit 2; }
src=$(cd "$(dirname "$0")/.." && pwd)
name=portion-wake
for f in /etc/portion /opt/portion /var/lib/portion-ci-wake /usr/local/lib/portion /run/systemd/system/portion-update.service /etc/systemd/system/portion-update.service /etc/systemd/system/portion-ci-wake.path; do [[ ! -e $f && ! -L $f ]]; done
! getent passwd "$name" >/dev/null || exit 2
tmp=$(mktemp -d)
chmod 0700 "$tmp"
python=${TEST_PYTHON:?}
test -x /usr/sbin/sshd
systemctl --version >/dev/null
old=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
new=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
# The normal staged-release and health smoke are tested separately. Here the
# fake unit proves the actual path watch woke the same unit, without GitHub API calls.
install -d /etc/portion /usr/local/lib/portion /var/lib/portion-ci-wake/home /run/sshd
install -m 0755 "$src/deploy/ci-wake-shell.py" /usr/local/lib/portion/ci-wake-shell.py
useradd --system --user-group --no-create-home --home-dir /var/lib/portion-ci-wake/home --shell /usr/local/lib/portion/ci-wake-shell.py "$name"
install -o root -g "$name" -m 0620 /dev/null /var/lib/portion-ci-wake/request
install -d "/opt/portion/releases/$old" "/opt/portion/releases/$new"
touch "/opt/portion/releases/$old/.ready" "/opt/portion/releases/$new/.ready"
ln -s "/opt/portion/releases/$old" /opt/portion/current
printf '[Unit]\nDescription=Disposable wake test\n[Service]\nType=oneshot\nExecStart=/usr/bin/ln -sfn /opt/portion/releases/%s /opt/portion/current\n' "$new" >/run/systemd/system/portion-update.service
install -m 0644 "$src/deploy/portion-ci-wake.path" /run/systemd/system/portion-ci-wake.path
systemctl daemon-reload
systemctl start portion-ci-wake.path
cleanup(){
  [[ -z ${sshd_pid:-} ]] || kill "$sshd_pid" 2>/dev/null || true
  [[ -z ${http_pid:-} ]] || kill "$http_pid" 2>/dev/null || true
  systemctl stop portion-ci-wake.path portion-update.service || true
  rm -rf -- "$tmp"
}
trap cleanup EXIT
ssh-keygen -q -t ed25519 -N '' -f "$tmp/host"
ssh-keygen -q -t ed25519 -N '' -f "$tmp/client"
awk '{print "restrict,command=\"portion-ci-gate\" "$1" "$2}' "$tmp/client.pub" >/etc/portion/ci-wake.authorized_keys
cat > "$tmp/health.py" <<'PY'
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import json
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == '/healthz' and self.headers['Host'] == 'fixture.invalid' else 404)
        self.end_headers(); self.wfile.write(b'{"status":"ok"}')
    def log_message(self, *_): pass
with HTTPServer(('127.0.0.1',0),H) as http:
    Path('/var/lib/portion-ci-wake/health.json').write_text(json.dumps({'port':http.server_port,'host':'fixture.invalid'}))
    http.serve_forever()
PY
/usr/bin/python3 -I "$tmp/health.py" & http_pid=$!
for n in {1..30}; do [[ -s /var/lib/portion-ci-wake/health.json ]] && break; sleep .1; done
chmod 0644 /var/lib/portion-ci-wake/health.json /etc/portion/ci-wake.authorized_keys
port=$(/usr/bin/python3 -c 'import socket; s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')
cat > "$tmp/sshd_config" <<EOF
HostKey $tmp/host
PidFile $tmp/sshd.pid
Port $port
ListenAddress 127.0.0.1
UsePAM yes
StrictModes yes
AllowUsers $name
Include $src/deploy/portion-ci-wake.sshd
EOF
/usr/sbin/sshd -t -f "$tmp/sshd_config"
/usr/sbin/sshd -T -f "$tmp/sshd_config" -C "user=$name,host=localhost,addr=127.0.0.1" >"$tmp/effective"
for line in 'disableforwarding yes' 'permittty no' 'authenticationmethods publickey' 'forcecommand portion-ci-gate'; do grep -Fxq "$line" "$tmp/effective"; done
/usr/sbin/sshd -De -f "$tmp/sshd_config" > "$tmp/sshd.log" 2>&1 & sshd_pid=$!
for n in {1..30}; do [[ -f $tmp/sshd.pid ]] && break; sleep .1; done
pin=$(awk '{print $1" "$2}' "$tmp/host.pub")
printf 'portion-ci-trusted %s\n' "$pin" >"$tmp/known_hosts"
ssh_test=(ssh -F /dev/null -nT -i "$tmp/client" -l "$name" -p "$port" -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o HostKeyAlias=portion-ci-trusted -o GlobalKnownHostsFile=/dev/null -o "UserKnownHostsFile=$tmp/known_hosts" 127.0.0.1)
[[ $("${ssh_test[@]}" status) == "$old" ]]
if "${ssh_test[@]}" extra || "${ssh_test[@]}" wake extra || "${ssh_test[@]}"; then exit 1; fi
[[ $(readlink -f /opt/portion/current) == "/opt/portion/releases/$old" ]]
# Run the actual workflow step against the local, pinned server.
"$python" - "$src/.github/workflows/wake.yml" >"$tmp/step" <<'PY'
import sys,yaml
w=yaml.load(open(sys.argv[1]),Loader=yaml.BaseLoader)
print(w["jobs"]["notify"]["steps"][1]["run"])
PY
mkdir "$tmp/bin"
printf '#!/bin/sh\nprintf "%%s\\n" "$TESTED_SHA"\n' >"$tmp/bin/gh"
chmod +x "$tmp/bin/gh"
export PATH="$tmp/bin:$PATH" WAKE_HOST=127.0.0.1 WAKE_PORT="$port" HOST_KEY="$pin" TESTED_SHA="$new" RUNNER_TEMP="$tmp" GITHUB_REPOSITORY=example/fixture
PRIVATE_KEY=$(cat "$tmp/client"); export PRIVATE_KEY
bash "$tmp/step"
[[ $("${ssh_test[@]}" status) == "$new" && $(cat /var/lib/portion-ci-wake/request) == wake ]]
touch /run/portion-maintenance
[[ $("${ssh_test[@]}" status) == pending ]]
rm /run/portion-maintenance
echo 'Loopback restricted SSH, systemd path, exact healthy receipt and maintenance checks passed.'
