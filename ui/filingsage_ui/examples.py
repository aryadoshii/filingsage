"""Every example question the dashboard shows, in one place.

An example that gets "not enough evidence" is the worst first impression the
product can make, and only a live run can tell: after changing parsing,
retrieval or these strings, run `python scripts/check_example_questions.py`.
"""

# The Ask page's "Try asking" buttons.
ASK_EXAMPLES: list[str] = [
    "What are Apple's main competitive risks?",
    "How did Amazon's net sales change in its latest quarter?",
    "Are there any ongoing legal proceedings at JPMorgan?",
]

# Shown greyed out in a company page's question box, where the search is
# already limited to that company.
COMPANY_EXAMPLE = "What are the biggest risks management describes?"
