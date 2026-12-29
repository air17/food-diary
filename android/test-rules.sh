#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
base=src/main/java/eu/air17/portion/health
javac --release 17 -d "$tmp" "$base/SyncRules.java" "$base/ChangePage.java" tests/RulesTest.java
java -ea -cp "$tmp" eu.air17.portion.health.RulesTest
