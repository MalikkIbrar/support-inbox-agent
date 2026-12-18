"""One email in -> {category, confidence, draft, sources, escalate, reason} out. Pure function of (email, KB, LLM)."""
from __future__ import annotations

from app.config import get_settings
from app.kb import KnowledgeBase
from app.llm import LLM

ALWAYS_ESCALATE = {"legal_risk"}


def process_email(email: dict, kb: KnowledgeBase, llm: LLM) -> dict:
    s = get_settings()
    category, cls_conf = llm.classify(email["subject"], email["body"])
    hits = kb.search(f"{email['subject']} {email['body']}", k=3)
    top = hits[0][1] if hits else 0.0
    confidence = round(0.4 * cls_conf + 0.6 * top, 2)
    sources = [{"source": c.source, "heading": c.heading, "score": round(sc, 2)} for c, sc in hits]

    reason = None
    if category in ALWAYS_ESCALATE:
        reason = f"'{category}' topics always go to a human"
    elif not hits:
        reason = "nothing in the knowledge base matches this question"
    elif confidence < s.escalate_below:
        reason = f"confidence {confidence:.2f} is below the {s.escalate_below:.2f} threshold"

    draft = llm.draft(email["sender"], email["subject"], email["body"], [c for c, _ in hits], category) if hits else ""
    return {"category": category, "confidence": confidence, "draft": draft, "sources": sources,
            "escalate": reason is not None, "reason": reason}
