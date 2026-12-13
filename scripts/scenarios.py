"""The demo scenarios: what each developer asks their agent to do.

The dashboard's one-click buttons send the same texts.
"""

SCENARIOS = {
    1: {
        "title": "Backend renames a field (breaking, needs approval)",
        "tasks": [
            {"agent": "backend",
             "text": "Rename the expense field amount to amount_inr so the currency is explicit."},
        ],
    },
    2: {
        "title": "Backend adds paging (safe, goes straight through)",
        "tasks": [
            {"agent": "backend",
             "text": "Add paging to GET /expenses: optional limit (default 5) and offset query parameters, "
                     "so the frontend can load expenses a page at a time with a \"Load more\" button."},
        ],
    },
    3: {
        "title": "Frontend asks for a category field",
        "tasks": [
            {"agent": "frontend",
             "text": "Show a category for each expense (Food, Travel, Bills or Other): a Category column in "
                     "the table and a dropdown labelled Category in the add form."},
        ],
    },
}
