from decimal import Decimal


def score_multiple_select(selected_option_ids, correct_option_ids, marks):
    """Score distinct selections against the configured correct options."""
    selected = set(selected_option_ids)
    correct = set(correct_option_ids)
    if not correct:
        return Decimal(0)
    net_correct = len(selected & correct) - len(selected - correct)
    return min(marks, max(Decimal(0), marks * net_correct / len(correct)))
