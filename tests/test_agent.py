import json

from app.agent import process_email
from app.kb import KnowledgeBase
from app.llm import OfflineLLM

KB = KnowledgeBase.load("data/kb")
LLM = OfflineLLM()


def run(subject, body, sender="Test User <t@example.com>"):
    return process_email({"sender": sender, "subject": subject, "body": body}, KB, LLM)


def test_retrieval_finds_the_right_policy():
    top = KB.search("how long does international shipping take to canada")[0][0]
    assert top.source == "shipping.md"
    assert KB.search("I forgot my password reset email never arrives")[0][0].source == "account_and_login.md"


def test_confident_question_gets_a_grounded_draft():
    r = run("Refund for my headphones", "How do I return them and get my money back? They are unused.")
    assert r["category"] == "refund" and not r["escalate"]
    assert "30 days" in r["draft"] and r["draft"].startswith("Hi Test,")
    assert r["sources"][0]["source"] == "refunds.md"


def test_legal_threats_always_escalate_even_if_the_kb_matches():
    r = run("Final warning", "Give me a full refund today or I will file a chargeback and call my lawyer about a refund.")
    assert r["category"] == "legal_risk" and r["escalate"] and "always go to a human" in r["reason"]


def test_vague_email_is_escalated_not_guessed():
    r = run("hi", "just checking")
    assert r["escalate"] and r["draft"] == "" and "knowledge base" in r["reason"]


def test_low_confidence_escalates(monkeypatch):
    monkeypatch.setenv("ESCALATE_BELOW", "0.99")
    assert run("Where is my order?", "tracking has not updated for days")["escalate"]


def test_sample_inbox_mix():
    emails = json.load(open("data/sample_emails.json", encoding="utf-8"))
    results = [run(e["subject"], e["body"], e["sender"]) for e in emails]
    esc = sum(r["escalate"] for r in results)
    assert 2 <= esc <= len(emails) // 2          # some escalate, most are answered
    assert all(r["draft"] for r in results if not r["escalate"])


def test_keywords_match_whole_words_only():
    # "express" contains "press"; "issue" contains "sue" - neither is a legal threat
    r = run("Do you ship internationally?", "Is express shipping available to Canada? No issue if not.")
    assert r["category"] == "shipping" and not r["escalate"]
