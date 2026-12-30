"""Private archive retrieval and conservative, review-only restoration proposals."""

import re
import unicodedata
from difflib import SequenceMatcher

from .db import dto, food_doc, ratio
from .models import CORE_NUTRIENTS, TRACKED, Food


class Clarification(ValueError):
    """Fixed owner-facing explanation; no write has taken place."""


def words(s):
    s = unicodedata.normalize("NFKC", s).casefold().replace("ё", "е")
    # Keep percentages, decimal amounts and other numbers as variant identifiers.
    return tuple(re.findall(r"\d+(?:[.,]\d+)?%?|[^\W\d_]+", s.replace(",", ".")))


def names(card):
    return [card["name"], *card.get("aliases", [])]


def similar_token(a, b):
    if a == b:
        return True
    if a[0].isdigit() or b[0].isdigit() or min(len(a), len(b)) < 4:
        return False
    return SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.82


def match_level(query, candidate):
    """2 = identical normalized name, 1 = same words (minor typo/order), else 0."""
    q, n = words(query), words(candidate)
    if not q or not n:
        return 0
    if q == n:
        return 2
    if len(q) != len(n):
        return 0
    return int(all(similar_token(a, b) for a, b in zip(sorted(q), sorted(n), strict=True)))


def incompatible_variant(query, card):
    """Do not resolve one explicitly named modifier to another (e.g. brand, flavour or strength).
    Translations and omitted qualifiers may be suggested, but never silently accepted.
    """
    if any(match_level(query, n) for n in names(card)):
        return False
    ignore = {"с", "со", "в", "из", "и", "de", "con", "the", "with", "y"}
    q = set(words(query)) - ignore
    canonical = set(words(card["name"])) - ignore
    qnums, nnums = ({w for w in parts if w[0].isdigit()} for parts in (q, canonical))
    if qnums and nnums and qnums != nnums:
        return True

    def related(w, v):
        return similar_token(w, v) or (min(len(w), len(v)) >= 5 and w[:5] == v[:5])

    # A translated alias is often more informative than the label's canonical name.
    conflicts = []
    for label in names(card):
        n = set(words(label)) - ignore
        if not (q & n):
            continue
        left, right = q - n, n - q
        conflicts.append(
            any(not any(related(w, v) for v in right) for w in left)
            and any(not any(related(w, v) for w in left) for v in right)
        )
    return bool(conflicts) and all(conflicts)


def rank_archived(cards, request):
    # Bound work even across many follow-ups. This is a shortlist, never a merge decision.
    query = tuple(dict.fromkeys(words(request[-2000:])))[:160]
    counts = []
    terms = set(query)
    prefixes = {t[:3] for t in query if len(t) >= 3}
    for card in cards:
        best = 0
        for label in names(card):
            parts = set(words(label))
            if not parts:
                continue
            hits = len(parts & terms)
            stems = sum(t[:3] in prefixes for t in parts if len(t) >= 3)
            # Single-word typo with a changed first letter should still be discoverable.
            fuzzy = (
                not (hits or stems)
                and len(parts) == 1
                and any(similar_token(next(iter(parts)), t) for t in query)
            )
            score = (4 * hits + stems + int(fuzzy)) / len(parts)
            best = max(best, score)
        if best:
            counts.append((-best, card["id"], card))
    return [item[-1] for item in sorted(counts)[:12]]


def enrichment(card, proposed):
    if card["unit"] != proposed.unit:
        raise Clarification("У архивной карточки другая единица. Уточни количество в её единицах.")
    scaled = ratio(dto(proposed.nutrients), card["base_qty"], proposed.base_qty)
    extra = {
        k: v
        for k, v in scaled.items()
        if k in TRACKED and v is not None and card["nutrients"].get(k) is None
    }
    nutrients = {**card["nutrients"], **extra}
    if any(nutrients.get(k) is None for k in CORE_NUTRIENTS):
        raise Clarification(
            "Нашлась архивная карточка, но для возврата не хватает КБЖУ или насыщенных жиров. Уточни продукт или пришли этикетку."
        )
    result = Food.model_validate(
        {
            **card,
            "archived": False,
            "nutrients": nutrients,
            "estimated": list(dict.fromkeys([*card["estimated"], *extra])),
        }
    )
    return food_doc(result), extra
