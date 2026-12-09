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

# Follow-ups offered after an answer, keyed by the section of its top source;
# {company} is that source's company. Fixed text, no model call. Unlike the
# examples above, scripts/check_example_questions.py does not ask these live
# (a sample is spot-checked by hand when they change).
FOLLOW_UP_TEMPLATES: dict[str, list[str]] = {
    "risk_factors": [
        "What does {company} say about competition?",
        "How does {company} describe its regulatory risks?",
        "What risks does {company} say could hurt its results?",
    ],
    "mdna": [
        "What drove {company}'s revenue in its latest quarter?",
        "What does {company} say about its operating expenses?",
        "How did {company}'s net income change in its latest quarter?",
    ],
    "press_release": [
        "What drove {company}'s revenue in its latest quarter?",
        "What did {company} say about its outlook?",
        "How did {company}'s net income change in its latest quarter?",
    ],
    "legal_proceedings": [
        "What legal proceedings is {company} involved in?",
        "Does {company} expect legal matters to affect its results?",
    ],
    "business": [
        "How does {company} make money?",
        "What does {company} say about its competitors?",
    ],
}
FOLLOW_UP_DEFAULT: list[str] = [
    "What are the biggest risks {company} describes?",
    "How did {company}'s revenue change in its latest quarter?",
    "Are there any ongoing legal proceedings at {company}?",
]
