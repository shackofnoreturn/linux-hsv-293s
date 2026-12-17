"""Searchable, grouped view of the action catalog. Pure data: no Tk."""

from __future__ import annotations

from mbox_streamdeck import actions


def matches(spec: actions.ActionSpec, query: str) -> bool:
    """Every word of the query must appear in the title, description, category or id (case-insensitive)."""
    words = query.casefold().split()
    if not words:
        return True
    haystack = " ".join((spec.title, spec.description, spec.category, spec.id)).casefold()
    return all(word in haystack for word in words)


def search(query: str = "") -> list[tuple[str, list[actions.ActionSpec]]]:
    """(category, actions) groups in catalog category order. Empty groups are dropped."""
    groups = []
    for category in actions.CATEGORIES:
        found = [spec for spec in actions.ACTIONS if spec.category == category and matches(spec, query)]
        if found:
            groups.append((category, found))
    return groups


def choice_label(spec: actions.ActionSpec) -> str:
    """Label for the inspector's action dropdown, prefixed with the category so the list reads as grouped."""
    return f"{spec.category} · {spec.title}"


def choices() -> list[tuple[str, actions.ActionSpec]]:
    """Every catalog action as (label, spec), grouped by category in catalog order."""
    return [(choice_label(spec), spec) for _, group in search() for spec in group]


def action_for_choice(label: str) -> actions.ActionSpec | None:
    for text, spec in choices():
        if text == label:
            return spec
    return None
