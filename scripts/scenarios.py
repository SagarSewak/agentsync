"""The demo scenarios: what each developer asks their agent to do."""

SCENARIOS = {
    1: {
        "title": "Backend renames a field (breaking)",
        "tasks": [
            {"agent": "backend",
             "text": "Rename the expense field amount to amount_inr so the currency is explicit."},
        ],
    },
}
