"""Merge AI-drafted medicines and lab tests that name the same thing.

The scribe model can mention one medicine twice in a single answer, for example
"Paracetamol" and "Paracetamol 500 mg tablets", or "Panadol (paracetamol)", or in
both its complete and incomplete prescription lists. These helpers give each
name a set of comparison keys (dose amounts, dosage-form words and punctuation
removed; a bracketed name counted too), so such entries merge into one draft.
"""

import re

_DOSE_AMOUNT = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:mg|mcg|µg|ug|g|gm|grams?|ml|l|iu|units?|%|mmol|meq)\b", re.IGNORECASE
)
_FORM_WORDS = {
    "tab", "tabs", "tablet", "tablets", "cap", "caps", "capsule", "capsules", "syrup", "suspension",
    "solution", "injection", "inj", "drops", "drop", "cream", "ointment", "gel", "inhaler", "spray",
    "sachet", "sachets", "oral", "po", "iv", "im", "sr", "er", "xr", "mr", "dt", "forte", "plus",
}


def _normalize(text: str) -> str:
    text = _DOSE_AMOUNT.sub(" ", text.casefold())
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return " ".join(word for word in text.split() if word not in _FORM_WORDS and not word.isdigit())


# Common brand names -> generic, so "Panadol" and "paracetamol" count as one medicine.
# Keep entries unambiguous (single-ingredient brands, or combos mapped to the combo).
BRAND_TO_GENERIC = {
    "panadol": "paracetamol", "calpol": "paracetamol", "tylenol": "paracetamol", "acetaminophen": "paracetamol",
    "provas": "paracetamol", "febrol": "paracetamol",
    "brufen": "ibuprofen", "advil": "ibuprofen", "motrin": "ibuprofen", "nurofen": "ibuprofen",
    "disprin": "aspirin", "loprin": "aspirin", "ecotrin": "aspirin",
    "ponstan": "mefenamic acid", "voltaren": "diclofenac", "voltral": "diclofenac", "dicloran": "diclofenac",
    "augmentin": "amoxicillin clavulanate", "amoxil": "amoxicillin",
    "flagyl": "metronidazole", "cipro": "ciprofloxacin", "ciproxin": "ciprofloxacin",
    "zithromax": "azithromycin", "azomax": "azithromycin",
    "risek": "omeprazole", "losec": "omeprazole", "nexium": "esomeprazole", "nexum": "esomeprazole",
    "zantac": "ranitidine", "motilium": "domperidone", "gravinate": "dimenhydrinate",
    "zyrtec": "cetirizine", "rigix": "cetirizine", "claritin": "loratadine", "softin": "loratadine",
    "ventolin": "salbutamol", "albuterol": "salbutamol",
    "glucophage": "metformin", "lipitor": "atorvastatin", "norvasc": "amlodipine",
    "lasix": "furosemide", "imodium": "loperamide", "buscopan": "hyoscine butylbromide",
}


def name_keys(name: str | None) -> set[str]:
    """Comparison keys for a medicine or test name; empty when nothing usable is left."""
    if not name:
        return set()
    text = str(name)
    inside = re.findall(r"\(([^)]*)\)", text)
    outside = re.sub(r"\([^)]*\)", " ", text)
    keys = {key for key in (_normalize(part) for part in [outside, *inside]) if key}
    # A brand counts as its generic. Only an exact brand name maps: "Panadol Extra"
    # (paracetamol + caffeine) is a different product and must stay separate.
    keys |= {BRAND_TO_GENERIC[key] for key in list(keys) if key in BRAND_TO_GENERIC}
    return keys


_MERGED_FIELDS = ("dose", "route", "frequency", "instructions", "duration_days", "rxnorm_code")


def merge_prescriptions(items: list[dict]) -> list[dict]:
    """One draft per medicine; details missing from one mention are filled from another."""
    groups: list[tuple[set[str], dict]] = []
    for item in items:
        keys = name_keys(item.get("medication_name"))
        target = next((group for group in groups if keys and group[0] & keys), None)
        if target is None:
            groups.append((set(keys), dict(item)))
            continue
        target[0].update(keys)
        merged = target[1]
        for field in _MERGED_FIELDS:
            current = merged.get(field)
            if (current is None or (isinstance(current, str) and not current.strip())) and item.get(field):
                merged[field] = item[field]
    return [merged for _, merged in groups]


def merge_lab_orders(items: list[dict]) -> list[dict]:
    seen: list[set[str]] = []
    result = []
    for item in items:
        keys = name_keys(item.get("test_name"))
        if keys and any(keys & existing for existing in seen):
            continue
        seen.append(keys)
        result.append(item)
    return result
