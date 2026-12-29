#!/usr/bin/env python3
"""Offline selector for the owner's official ChatGPT data export; does not parse meals or upload data."""

import argparse
import json
import os
from pathlib import Path
from datetime import datetime, UTC


def visible(c):
    mapping = c.get("mapping") or {}
    node = c.get("current_node")
    chain = []
    seen = set()
    # Ignore abandoned edit branches to avoid counting the same meal from multiple alternate replies.
    while node and node in mapping and node not in seen:
        seen.add(node)
        obj = mapping[node]
        chain.append(obj)
        node = obj.get("parent")
    for n in reversed(chain):
        m = n.get("message") or {}
        role = (m.get("author") or {}).get("role")
        if role not in ("user", "assistant") or m.get("channel") in ("analysis", "commentary"):
            continue
        if (m.get("metadata") or {}).get("is_visually_hidden_from_conversation"):
            continue
        content = m.get("content") or {}
        if content.get("content_type") not in ("text", "multimodal_text"):
            continue
        parts = [p for p in (content.get("parts") or []) if isinstance(p, str)]
        attachments = any(isinstance(p, dict) for p in (content.get("parts") or []))
        if not parts and not attachments:
            continue
        t = m.get("create_time")
        yield {
            "conversation_id": c.get("conversation_id") or c.get("id"),
            "message_id": m.get("id") or n.get("id"),
            "utc": datetime.fromtimestamp(t, UTC).isoformat() if isinstance(t, (int, float)) else None,
            "role": role,
            "text": "\n".join(parts),
            "attachment_omitted": attachments,
        }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("export", type=Path)
    p.add_argument("--match", help="List title/ID matches only, no message bodies")
    p.add_argument(
        "--id", action="append", default=[], help="Explicit allowed conversation id; repeat if needed"
    )
    p.add_argument("--out", type=Path, help="New private JSONL file outside the repository")
    a = p.parse_args()
    obj = json.loads(a.export.read_text(encoding="utf-8-sig"))
    if not isinstance(obj, list):
        raise SystemExit("Expected official conversations.json array")
    if a.match and not a.id:
        for c in obj:
            if a.match.casefold() in str(c.get("title", "")).casefold():
                print(c.get("conversation_id") or c.get("id"), c.get("title"))
        return
    if not a.id or not a.out:
        raise SystemExit("Use --match for discovery or --id ... --out <new-private-file>")
    if a.out.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
        raise SystemExit("Never extract private messages inside this checkout.")
    chosen = {
        str(c.get("conversation_id") or c.get("id")): c
        for c in obj
        if (c.get("conversation_id") or c.get("id")) in a.id
    }
    if set(a.id) - chosen.keys():
        raise SystemExit("One of the requested IDs was not found; no file written.")
    out = os.open(a.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    count = 0
    with os.fdopen(out, "w", encoding="utf-8") as fp:
        for c in chosen.values():
            for row in visible(c):
                fp.write(json.dumps(row, ensure_ascii=False) + "\n")
                count += 1
    print(
        "Selected private messages:",
        count,
        ". Review corrections and prepare a version:1 private transfer; this is not a meals import.",
    )


if __name__ == "__main__":
    main()
