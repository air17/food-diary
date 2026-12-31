#!/usr/bin/env python3
"""Offline child-process fixture. No network, credentials or OpenAI calls."""

import json
import sys
from pathlib import Path

mode = Path(__file__).with_suffix(".mode")
mode = mode.read_text().strip() if mode.exists() else "ok"
search = 'web_search="live"' in sys.argv
assert search or 'web_search="disabled"' in sys.argv
assert "features.shell_tool=false" in sys.argv
assert "features.apps=false" in sys.argv
assert "features.browser_use=false" in sys.argv


def emit(x):
    print(json.dumps(x, ensure_ascii=False), flush=True)


for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    p = msg.get("params") or {}
    if "id" not in msg:
        continue
    answer = {}
    if method == "account/read":
        answer = {"account": {"type": "apiKey" if mode == "apikey" else "chatgpt"}}
    elif method == "config/read":
        answer = {
            "config": {
                "mcp_servers": {"disabled-service": {}},
                "web_search": "live" if search and mode != "search_config" else "disabled",
            }
        }
    elif method == "thread/start":
        assert p["config"].get("mcp_servers.disabled-service.enabled") is False
        assert p["config"]["web_search"] == ("live" if search else "disabled")
        assert p["ephemeral"] is True and p["environments"] == [] and p["modelProvider"] == "openai"
        assert p["approvalPolicy"] == "never" and p["sandbox"] == "read-only" and p["dynamicTools"] == []
        answer = {
            "modelProvider": "openai",
            "model": p.get("model", "demo"),
            "thread": {"id": "t1", "ephemeral": True, "environments": ["wrong"] if mode == "env" else []},
            "sandbox": {"type": "readOnly", "networkAccess": False},
            "approvalPolicy": "never",
        }
    elif method == "mcpServerStatus/list":
        answer = {"data": ([{"runtimeStatus": "connected"}] if mode == "mcp" else []), "nextCursor": None}
    elif method == "hooks/list":
        answer = {"data": ([{"hooks": [{"enabled": True}], "errors": []}] if mode == "hook" else [])}
    elif method == "turn/start":
        assert mode not in ("env", "hook", "mcp", "apikey"), "private data was sent before isolation"
        assert p["outputSchema"]["additionalProperties"] is False
        # Interleaving before ack is allowed by the actual JSONL protocol.
        ctx = json.loads(p["input"][0]["text"])
        obj = {"mode": "answer", "message": "Демо: " + str(ctx.get("request", "")), "actions": []}
        if len(p["input"]) > 1:
            image = p["input"][1]
            assert set(p["input"][0]) == {"type", "text", "text_elements"}
            assert set(ctx) == {"comment"} and image["type"] == "image"
            assert image["url"].startswith("data:image/jpeg;base64,/9j/") and image["detail"] == "high"
            assert "ingredients" in p["outputSchema"]["properties"] and not p["environments"]
            obj = {
                "name": "Проверка фото",
                "base_qty": 100,
                "unit": "g",
                "ingredients": None,
                "nutrients": {"kcal": 300},
                "estimated": [],
                "servings": [{"name": "Упаковка", "quantity": 250, "unit": "g"}],
                "message": "Сверь этикетку",
            }
        props = p["outputSchema"]["properties"]
        if "options" in props:
            obj = {"message": "Synthetic advice", "options": []}
        if search:
            assert set(ctx) == {"products"} and len(p["input"]) == 1
            assert all("private" not in name for name in ctx["products"])
            assert set(props) == {"findings"}
            obj = {"findings": "Synthetic product, 200 kcal/100 g, https://example.invalid/label"}
            if mode not in ("search_missing", "search_config"):
                emit(
                    {
                        "method": "item/completed",
                        "params": {
                            "threadId": "t1",
                            "turnId": "turn1",
                            "item": {"type": "webSearch", "query": "synthetic product"},
                        },
                    }
                )
            if mode == "search_shell":
                emit(
                    {
                        "method": "item/started",
                        "params": {
                            "threadId": "t1",
                            "turnId": "turn1",
                            "item": {"type": "commandExecution"},
                        },
                    }
                )
        elif "public_food_lookup" in props:
            obj["public_food_lookup"] = ["Synthetic product"] if mode.startswith("search_") else []
            if mode == "private_search":
                emit(
                    {
                        "method": "item/started",
                        "params": {"threadId": "t1", "turnId": "turn1", "item": {"type": "webSearch"}},
                    }
                )
        elif mode.startswith("search_"):
            if len(p["input"]) > 1:
                assert "public_food_evidence" in json.loads(p["input"][-1]["text"])
            else:
                assert "public_food_evidence" in ctx
            obj["message"] = "Source found: https://example.invalid/label"
        text = json.dumps(obj, ensure_ascii=False) if mode != "garbled" else "???"
        emit(
            {
                "method": "item/completed",
                "params": {
                    "threadId": "t1",
                    "turnId": "turn1",
                    "item": {"type": "agentMessage", "text": text},
                },
            }
        )
        if mode == "timeout":
            import time

            time.sleep(5)
        answer = {"turn": {"id": "turn1"}}
    emit({"id": msg["id"], "result": answer})
    if method == "turn/start":
        emit(
            {
                "method": "turn/completed",
                "params": {"threadId": "t1", "turn": {"id": "turn1", "status": "completed"}},
            }
        )
