"""'Draft with AI' (smartbillapp/ai_email.py): facts sent to the model and the number check.
Runs without Ollama or PostgreSQL."""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "smartbillproject.settings")
django.setup()

from smartbillapp import ai_email  # noqa: E402

INVOICE = {
    "company_name": "Falcon Steel Ltd", "publish_month": "September", "publish_year": "2026",
    "total_charged": 46275.33,
    "transactions": [
        {"payment_mode": "COC", "total_transactions": 451, "total_amount": 9876543.21, "total_charged": 40043.2},
        {"payment_mode": "IBFT", "total_transactions": 17, "total_amount": 120000.0, "total_charged": 209.89},
    ],
}


def test_facts_hold_only_aggregated_invoice_figures():
    facts = ai_email.build_facts("C1001", INVOICE)
    assert facts["invoice_month"] == "September 2026"
    assert facts["total_due_pkr"] == 46275.33
    assert [p["product"] for p in facts["products"]] == ["COC", "IBFT"]
    text = str(facts).lower()
    assert "account_number" not in text and "referemce" not in text and "debit" not in text


def test_number_check_accepts_real_figures_and_flags_invented_ones():
    facts = ai_email.build_facts("C1001", INVOICE)
    good = ("The total due for September 2026 is PKR 46,275.33. COC: 451 transactions, "
            "charges PKR 40,043.20. Please pay within 3 working days.")
    assert ai_email.unsupported_numbers(good, facts) == []
    bad = good + " Your volume grew by 12,345 and charges were PKR 99,999.00."
    assert ai_email.unsupported_numbers(bad, facts) == ["12,345", "99,999.00"]


def test_numbers_are_preformatted_for_the_model():
    formatted = ai_email._fmt(ai_email.build_facts("C1001", INVOICE))
    assert "46,275.33" in formatted and "9,876,543.21" in formatted


ALERT = {"date": "2026-09-14", "product": "IBFT", "amount_pkr": 750000.0,
         "number_of_transactions": 1, "why_flagged": "Amount is 40x this company's typical IBFT ticket"}


def _facts(with_alert=False):
    facts = ai_email.build_facts("C1001", INVOICE)
    facts.pop("unusual_transactions", None)          # independent of any trained artefacts on disk
    if with_alert:
        facts["unusual_transactions"] = [ALERT]
    return facts


def test_anomaly_rule_only_given_when_there_are_alerts():
    assert ai_email.RULE_NO_ALERTS in ai_email.system_prompt(_facts())
    assert ai_email.RULE_WITH_ALERTS not in ai_email.system_prompt(_facts())
    assert ai_email.RULE_WITH_ALERTS in ai_email.system_prompt(_facts(with_alert=True))


# The real failure: no alerts existed, but the model asked the customer to confirm one.
INVENTED = ("Dear Sir/Madam,\n\nThe total amount due is PKR 46,275.33.\n\n"
            "Please confirm any unusual transactions, such as those on 2026-09-01 for "
            "CHEQUE OUTSOURCING (PKR 1,000,000.00).\n\n"
            "Payment terms: Payment within three working days.\n\nKind regards,\nSmartBill")


def test_invented_alert_sentence_is_removed_when_there_are_no_alerts():
    cleaned = ai_email.remove_unfounded_alerts(INVENTED, _facts())
    assert "unusual" not in cleaned and "1,000,000.00" not in cleaned
    assert "46,275.33" in cleaned and "Payment terms" in cleaned and cleaned.endswith("SmartBill")


def test_real_alerts_are_kept():
    text = "Please confirm the unusual IBFT transaction on 2026-09-14 (PKR 750,000.00)."
    facts = _facts(with_alert=True)
    assert ai_email.remove_unfounded_alerts(text, facts) == text
    assert ai_email.unsupported_numbers(text, facts) == []


def test_segment_name_with_irregular_is_not_removed():
    text = "Your company is a low-volume mixed-product user (irregular)."
    assert ai_email.remove_unfounded_alerts(text, _facts()) == text


def test_model_is_asked_once_to_correct_invented_numbers():
    calls = []

    def fake_ask(facts, previous=None, problems=None):
        calls.append(problems)
        if previous is None:
            return "The total amount due is PKR 46,275.33. Charges rose by PKR 99,999.00."
        return "The total amount due is PKR 46,275.33."

    draft, bad = ai_email.write_draft(_facts(), ask=fake_ask)
    assert calls == [None, ["99,999.00"]]
    assert bad == [] and "99,999.00" not in draft


def test_correction_kept_only_if_it_is_better():
    def stubborn(facts, previous=None, problems=None):
        return "Charges were PKR 99,999.00 and PKR 88,888.00." if previous else "Charges were PKR 99,999.00."

    draft, bad = ai_email.write_draft(_facts(), ask=stubborn)
    assert bad == ["99,999.00"]          # the first draft is kept and the warning still shows
