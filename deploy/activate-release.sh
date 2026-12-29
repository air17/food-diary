#!/usr/bin/env bash
# Root-owned activation helper; never sources a staged release or runs its code as root.
set -Eeuo pipefail
[[ $(id -u) == 0 ]] || { echo "Run via portion-activate.service"; exit 1; }
exec 9>/run/lock/portion-deploy.lock; flock -n 9 || exit 0
[[ -f /var/lib/portion-deploy/candidate ]] || exit 0
[[ ! -L /var/lib/portion-deploy/candidate ]]
read -r sha </var/lib/portion-deploy/candidate
[[ $sha =~ ^[a-f0-9]{40}$ ]]
if [[ -f /var/lib/portion-release-state/rejected ]] && [[ $(cat /var/lib/portion-release-state/rejected) == "$sha" ]]; then echo 'This failed release is quarantined';exit 0;fi
candidate=/opt/portion/releases/$sha
[[ -d $candidate && ! -L $candidate && -f $candidate/.ready && $(realpath -- "$candidate") == "$candidate" ]]
old=$(realpath /opt/portion/current)
[[ $old == /opt/portion/releases/* && -f $old/.ready ]]
[[ $old != "$candidate" ]] || exit 0
source /etc/portion/web.env
host=${PORTION_ORIGIN#https://}; host=${host#http://}
health(){ curl -fsS --noproxy '*' --max-time 2 -H "Host: $host" "http://127.0.0.1:$PORTION_PORT/healthz" >/dev/null; }
switch_to(){ ln -sfn -- "$1" /opt/portion/.next; mv -Tf -- /opt/portion/.next /opt/portion/current; }
wait_health(){ for i in {1..25}; do if health && [[ -S /run/portion-codex/worker.sock ]] && systemctl is-active --quiet portion-codex.service; then return 0; fi; sleep .6; done; return 1; }
# Deny public reads/writes before stopping web, including from the newly started release.
touch /run/portion-maintenance
systemctl stop portion-web.service
backup=/var/lib/portion/backups/pre-upgrade-$(date -u +%Y%m%dT%H%M%SZ).sqlite3
if ! ( cd "$old" && runuser -u portion -- env PORTION_ORIGIN="$PORTION_ORIGIN" PORTION_DATA=/var/lib/portion "$old/.venv/bin/python" -m portion.admin backup "$backup" ); then
    systemctl start portion-web.service; rm -f /run/portion-maintenance; echo "Backup failed, old release retained" >&2; exit 1
fi
switch_to "$candidate"
if systemctl restart portion-codex.service && systemctl start portion-web.service && wait_health; then
    rm -f /run/portion-maintenance; echo "Activated $sha"; exit 0
fi
printf '%s\n' "$sha" >/var/lib/portion-release-state/rejected
echo "New release failed; recovering the prior release" >&2
systemctl stop portion-web.service
switch_to "$old"
runuser -u portion -- /usr/bin/python3 /usr/local/lib/portion/recover.py "$backup"
systemctl restart portion-codex.service; systemctl start portion-web.service
if wait_health; then rm -f /run/portion-maintenance; echo "Rollback complete" >&2; else echo "Maintenance retained; inspect services" >&2; fi
exit 1
