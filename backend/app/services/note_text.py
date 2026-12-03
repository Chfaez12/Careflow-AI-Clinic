"""Remove AI-draft wording that is meant for the doctor, not for a saved note.

AI note suggestions start with a review banner ("DRAFT — AI-generated; requires
clinician review and signature.") and older drafts added reminders such as
"(dose, route, and frequency not stated)" to the plan. They help the doctor while
reviewing, but must not end up in the clinical note itself or in front of patients.
"""

import re

_DRAFT_BANNER = re.compile(r"^\s*DRAFT\s*[—-]\s*AI-generated;[^\n]*\n*", re.IGNORECASE)
_NOT_STATED = re.compile(
    r"\s*\((?:(?:dose|route|frequency)(?:,\s*|\s+and\s+|,\s*and\s+)?)+\s+(?:was\s+|were\s+)?not\s+stated\)",
    re.IGNORECASE,
)


def strip_ai_review_text(content: str | None) -> str:
    if not content:
        return content or ""
    text = _DRAFT_BANNER.sub("", content, count=1)
    text = _NOT_STATED.sub("", text)
    return text.strip()
