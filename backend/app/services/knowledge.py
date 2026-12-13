"""Tiny deterministic repair knowledge base (applied RAG-lite).

Keyword-matched inspection notes per service area, injected into the
structured-diagnosis prompt so the model grounds its answer in checks a
mechanic would actually perform. No embeddings, no network: the corpus is
small, curated, and versioned with the code. Swap for Bedrock Knowledge
Bases when a real manual corpus is available.
"""
from __future__ import annotations

# service -> (keywords, inspection notes)
_KB: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "battery_jumpstart": (
        ("wont start", "won't start", "clicking", "dead battery", "no crank", "dim lights"),
        (
            "Check battery voltage (12.4V+ healthy) and terminal corrosion/tightness.",
            "Load-test the battery; a jumpstart only masks a failing battery or alternator.",
            "Check alternator charging voltage (~14V running) before replacing parts.",
        ),
    ),
    "flat_tyre": (
        ("flat tyre", "puncture", "tyre pressure", "stepney", "nail in tyre"),
        (
            "Inspect tread and sidewall for the puncture object; note if sidewall is damaged (not repairable).",
            "Check spare tyre pressure and jack/wrench availability before driving.",
            "Avoid driving on a run-flat tyre beyond the manufacturer limit.",
        ),
    ),
    "towing": (
        ("overheat", "steam", "tow", "breakdown", "engine stopped", "coolant leak"),
        (
            "Do not open a hot coolant cap; check coolant level only when cold.",
            "Look for visible leaks at hoses, radiator and water pump before restarting.",
            "If overheating recurs, tow rather than risk head-gasket damage.",
        ),
    ),
    "fuel_delivery": (
        ("out of fuel", "fuel empty", "petrol khatam", "diesel empty", "fuel gauge"),
        (
            "Confirm the vehicle is safely parked before fuel delivery.",
            "After refuelling, prime diesel systems per manufacturer procedure if fitted.",
        ),
    ),
    "key_lockout": (
        ("locked", "key inside", "key lockout", "remote not working", "door locked"),
        (
            "Try the spare key and check remote battery before forced entry.",
            "Use a slim-jim/air-wedge only by a trained mechanic to avoid airbag/wiring damage.",
        ),
    ),
    "general_repair": (
        ("brake", "grinding", "noise", "vibration", "steering", "gear", "clutch", "ac", "warning light"),
        (
            "Brake grinding: inspect pad thickness and disc scoring; do not delay if pedal feels soft.",
            "Warning lights: note exact lamp colour/text; flashing red means stop now.",
            "AC/noise faults: check belts, pulleys and fluid levels during inspection.",
        ),
    ),
    "inspection": (
        ("check engine", "warning light", "diagnosis", "unknown", "strange", "weird"),
        (
            "Read stored fault codes with an OBD scanner before clearing any warning light.",
            "Record freeze-frame data (rpm, temperature) to reproduce the fault.",
        ),
    ),
}


def relevant_notes(text: str, limit: int = 2) -> list[str]:
    """Return inspection notes for the best keyword matches in ``text``."""
    lowered = (text or "").lower()
    scored: list[tuple[int, int, str]] = []
    for order, (service, (keywords, _notes)) in enumerate(_KB.items()):
        hits = sum(1 for kw in keywords if kw in lowered)
        if hits:
            scored.append((-hits, order, service))
    scored.sort()
    out: list[str] = []
    for _neg, _order, service in scored[:limit]:
        out.extend(_KB[service][1])
    return out


def knowledge_context(text: str, limit: int = 2) -> str:
    """Formatted KB block for a prompt, or '' when nothing matches."""
    notes = relevant_notes(text, limit=limit)
    if not notes:
        return ""
    joined = "\n".join(f"- {note}" for note in notes)
    return (
        "Relevant inspection checks (from the workshop knowledge base; "
        f"reference them, do not invent prices):\n{joined}\n"
    )
