"""Safe, local CLI to verify the Ubuntu web→Codex socket; live model turn is explicit."""

import argparse
import asyncio
import sys
from .codex import LOOKUP_PROBE, ModelError, via_socket
from .commands import Plan
from .settings import Settings


def main(argv=None):
    p = argparse.ArgumentParser()
    modes = p.add_mutually_exclusive_group()
    modes.add_argument(
        "--live",
        action="store_true",
        help="Spend one synthetic turn on the installed subscription; no private data",
    )
    modes.add_argument(
        "--search",
        action="store_true",
        help="Verify actual web-search event using only a generic public food.",
    )
    args = p.parse_args(argv)
    ctx = (
        {
            "request": "Ответь словом «готово» без записи в журнал",
            "profile": {"rules": []},
            "selected_day": "2030-01-02",
            "today": "2030-01-02",
            "days": {},
            "catalog": [],
        }
        if args.live
        else {"__portion_probe": "isolation"}
    )
    if args.search:
        ctx = LOOKUP_PROBE
    result = Plan.model_validate(asyncio.run(via_socket(Settings.env(), ctx)))
    if result.mode != "answer" or result.actions:
        raise ModelError("Ожидался текстовый ответ без действий.")
    if args.search and result.message != "web search verified":
        raise ModelError("Веб-поиск не подтверждён.")
    print(
        "OK: web search event verified on a public product; no diary data."
        if args.search
        else "OK: synthetic model turn; no diary change."
        if args.live
        else "OK: authenticated ChatGPT account and text-only isolated thread; no model turn."
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(
            str(e) if isinstance(e, ModelError) else "Probe failed; see INSTALL-AGENT.md", file=sys.stderr
        )
        sys.exit(1)
