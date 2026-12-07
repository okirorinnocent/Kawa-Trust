import re

KEYWORDS = {
    'Loan inquiry': {'loan', 'loans', 'borrow', 'borrowing', 'looni', 'ewola', 'okwewola', 'credit'},
    'Complaint': {'complaint', 'problem', 'issue', 'complain', 'dandaula', 'kizibu', 'obuzibu', 'wrong'},
    'Payment issue': {'payment', 'pay', 'paid', 'transaction', 'ssente', 'okusasula', 'sasula', 'deposit'},
}

def classify(text):
    words = set(re.findall(r"[a-zA-Z]+", text.lower()))
    scores = {label: len(words & terms) for label, terms in KEYWORDS.items()}
    highest = max(scores.values())
    winners = [label for label, score in scores.items() if score == highest]
    if highest == 0 or len(winners) > 1:
        return 'Needs human review', 'No unique keyword match; a reviewer should classify this text.'
    return winners[0], 'Illustrative keyword match only; Luganda and code-switching may be misclassified.'
