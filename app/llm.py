"""LLM access with two interchangeable back ends.

* AnthropicLLM  - used when ANTHROPIC_API_KEY is set. One call classifies and drafts from the retrieved KB text.
* OfflineLLM    - deterministic keyword classifier + template drafter. Zero network, zero keys: the demo and the
                  tests run on this, and it is clearly labelled as such in the UI and README.
"""
from __future__ import annotations

import json
import re
from typing import Protocol

from app.config import get_settings
from app.kb import Chunk, tokenize

CATEGORIES = ["billing", "refund", "shipping", "technical", "account", "legal_risk", "other"]

RULES: dict[str, list[str]] = {
    "refund": ["refund", "money back", "return", "reimburse", "cancel order"],
    "billing": ["invoice", "charged", "charge", "payment", "billing", "receipt", "subscription", "card", "price"],
    "shipping": ["shipping", "delivery", "delivered", "tracking", "package", "parcel", "courier", "arrive", "address"],
    "technical": ["error", "crash", "bug", "login", "log in", "app", "not working", "broken", "install", "sync", "slow"],
    "account": ["password", "account", "email address", "username", "delete my", "profile", "2fa", "verification"],
    "legal_risk": ["lawyer", "attorney", "sue", "lawsuit", "legal action", "chargeback", "fraud", "gdpr", "press", "journalist"],
}


class LLM(Protocol):
    name: str

    def classify(self, subject: str, body: str) -> tuple[str, float]: ...
    def draft(self, sender: str, subject: str, body: str, chunks: list[Chunk], category: str) -> str: ...


def _first_name(sender: str) -> str:
    m = re.match(r'\s*"?([^"<@]+?)"?\s*<', sender)
    raw = m.group(1) if m else sender.split("@")[0]
    return (raw.split() or ["there"])[0].replace(".", " ").title()


class OfflineLLM:
    name = "offline-demo-model"

    def classify(self, subject: str, body: str) -> tuple[str, float]:
        text = f"{subject} {subject} {body}".lower()
        def hits(k: str) -> int:                               # whole words only: "express" must not match "press"
            return len(re.findall(r"\b" + re.escape(k) + r"s?\b", text))
        if any(hits(k) for k in RULES["legal_risk"]):         # a legal/PR threat outranks every other topic
            return "legal_risk", 0.95
        scores = {c: sum(hits(k) for k in kws) for c, kws in RULES.items()}
        ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        (top, s1), (_, s2) = ranked[0], ranked[1]
        if s1 == 0:
            return "other", 0.2
        if top == "legal_risk":
            return top, 0.95
        return top, round(min(0.95, 0.5 + 0.15 * s1 - 0.1 * s2), 2)

    def draft(self, sender: str, subject: str, body: str, chunks: list[Chunk], category: str) -> str:
        name = _first_name(sender)
        answer = " ".join(c.text.strip().replace("\n", " ") for c in chunks[:2])
        answer = re.sub(r"\s+", " ", answer)[:700]
        return (f"Hi {name},\n\nThanks for getting in touch about \"{subject}\". {answer}\n\n"
                "If this does not fully solve it, just reply to this email and we will pick it up right away.\n\n"
                "Best regards,\nSupport Team")


class AnthropicLLM:
    def __init__(self, key: str, model: str):
        import anthropic  # imported lazily: not needed for offline mode
        self.client, self.model, self.name = anthropic.Anthropic(api_key=key), model, model

    def _ask(self, system: str, user: str, max_tokens: int = 700) -> str:
        r = self.client.messages.create(model=self.model, max_tokens=max_tokens, system=system,
                                        messages=[{"role": "user", "content": user}])
        return r.content[0].text

    def classify(self, subject: str, body: str) -> tuple[str, float]:
        out = self._ask("Classify a customer support email. Reply with JSON only: "
                        '{"category": one of %s, "confidence": 0..1}' % CATEGORIES, f"Subject: {subject}\n\n{body}", 100)
        try:
            data = json.loads(out[out.index("{"): out.rindex("}") + 1])
            cat = data["category"] if data["category"] in CATEGORIES else "other"
            return cat, float(data["confidence"])
        except (ValueError, KeyError):
            return "other", 0.2

    def draft(self, sender: str, subject: str, body: str, chunks: list[Chunk], category: str) -> str:
        kb = "\n\n".join(f"[{c.source} / {c.heading}]\n{c.text}" for c in chunks)
        return self._ask("You write customer-support replies. Use ONLY the knowledge-base excerpts. If they do not answer the "
                         "question, say a teammate will follow up. Be brief, warm, no invented policies.",
                         f"Customer: {sender}\nSubject: {subject}\n\n{body}\n\nKnowledge base:\n{kb}")


def get_llm() -> LLM:
    s = get_settings()
    return AnthropicLLM(s.anthropic_key, s.llm_model) if s.anthropic_key else OfflineLLM()
