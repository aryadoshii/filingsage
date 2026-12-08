"""gold/recency.py: which questions restrict the first search to recent
filings, and which must not."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from filingsage.gold.recency import RECENT_DAYS, asks_for_recent, recent_since


@pytest.mark.parametrize("question", [
    "How did Tesla describe demand in its latest quarter?",
    "What did Amazon say in its most recent filing?",
    "How is Amazon doing this quarter?",
    "What happened last quarter at Meta?",
    "Summarise Apple's recent results",
    "Any recent earnings surprises at NVIDIA?",
    "What is the LATEST guidance from Microsoft?",
    "What risks has Visa recently reported?",
    "How was the current quarter for UnitedHealth?",
    "What's the newest legal matter at JPMorgan?",
])
def test_questions_about_the_latest_results_trigger(question):
    assert asks_for_recent(question)


@pytest.mark.parametrize("question", [
    "What are Apple's main competitive risks?",
    "How has revenue grown over recent years?",          # multi-year, not recent
    "What did Tesla say about the last year?",
    "Does JPMorgan expect losses to last?",
    "What are the long-lasting effects of the tariffs?",
    "How does Apple manage lease terms for its latest 10-K?",  # the annual report
    "Summarise the latest annual report",
    "What were the latest results in Q2 2024?",          # a period was named
    "What did the most recent filing say about 2023?",
])
def test_other_questions_search_every_date(question):
    assert not asks_for_recent(question)


def test_the_window_is_180_days_back_from_today():
    today = date(2026, 12, 8)
    assert recent_since("latest results?", today=today) == today - timedelta(days=RECENT_DAYS)
    assert RECENT_DAYS == 180


def test_a_10k_form_filter_turns_it_off_but_other_forms_do_not():
    assert recent_since("latest risks?", form_type="10-K") is None
    assert recent_since("latest risks?", form_type="10-Q") is not None
