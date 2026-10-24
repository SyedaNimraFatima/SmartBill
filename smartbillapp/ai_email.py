"""'Draft with AI' for the invoice email - a local LLM (Ollama) writes the message.

Flow:  invoice figures + ML outputs  ->  facts (aggregated only)  ->  Ollama  ->
       number check  ->  draft in the Message box  ->  a person reviews and sends.

* Invoice figures come from the existing ``views.download_pdf`` code path, so the
  AI sees exactly the numbers printed in the attached PDF. No SQL is added or
  changed: the figures are captured on their way into ``generate_pdf``.
* ML context comes from the trained artefacts in ``ml_store/artifacts``
  (customer segment and growth from K-Means, anomaly alerts from Isolation Forest).
* Only aggregated figures are sent to the model - no account numbers or
  transaction references - and the model runs locally, so nothing leaves the machine.
* Guardrails: the anomaly instruction is only given when the month has alerts;
  sentences about unusual transactions are removed when there are none; every
  number in the draft is checked against the facts, the model is asked once to
  correct invented numbers, and any that remain are shown to the user before sending.

Settings (environment or .env):
    OLLAMA_URL    default http://localhost:11434
                  (from Docker: http://host.docker.internal:11434)
    OLLAMA_MODEL  default llama3.2
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

import requests
from django.conf import settings
from django.http import HttpRequest, JsonResponse, QueryDict
from django.views.decorators.http import require_POST

from . import views
from .views import custom_login_required

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2")
OLLAMA_TIMEOUT = int(os.environ.get("OLLAMA_TIMEOUT", "180"))

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]


# ------------------------------------------------------------- invoice figures
_capture = threading.local()


def _capturing(generate_pdf):
    """Wrap views.generate_pdf so the invoice data can be read on its way in.

    Only active while ``invoice_figures`` runs on this thread; otherwise it is a
    plain pass-through, so Download PDF and Send Email behave exactly as before.
    """
    def wrapper(*args, **kwargs):
        if getattr(_capture, "on", False):
            _capture.data = kwargs
        return generate_pdf(*args, **kwargs)
    wrapper._smartbill_capture = True
    return wrapper


if not getattr(views.generate_pdf, "_smartbill_capture", False):
    views.generate_pdf = _capturing(views.generate_pdf)


def invoice_figures(company_code: str):
    """Run the existing invoice view and return (data, error)."""
    req = HttpRequest()
    req.method = "GET"
    req.GET = QueryDict(mutable=True)
    req.GET["company_code"] = company_code
    _capture.on, _capture.data = True, None
    try:
        resp = views.download_pdf(req)
    finally:
        _capture.on = False
    data = _capture.data
    if resp.status_code != 200 or not data:
        return None, resp.content.decode(errors="ignore") or "Could not read the invoice figures."
    return data, None


# ----------------------------------------------------------------- ML context
def _artifact(name: str):
    path = Path(settings.ML_STORE) / "artifacts" / f"{name}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def ml_context(company_code: str, invoice_month: str | None) -> dict:
    """Segment and anomaly alerts for one company (empty if models are not trained)."""
    out = {}
    seg = _artifact("segments")
    if seg:
        row = next((c for c in seg.get("companies", []) if c.get("company_code") == company_code), None)
        if row:
            out["customer_segment"] = row["segment"]
            out["average_transactions_per_month"] = round(row["txn_per_month"])
            out["monthly_growth_percent"] = round(row["growth"] * 100, 1)
    an = _artifact("anomalies")
    # alerts are only relevant if they were scored on the month being invoiced
    if an and invoice_month and an.get("month") == invoice_month:
        alerts = [a for a in an.get("top", []) if a.get("company_code") == company_code][:3]
        if alerts:
            out["unusual_transactions"] = [{
                "date": a["transaction_date"],
                "product": a["payment_mode"],
                "amount_pkr": round(a["alert_amount"], 2),
                "number_of_transactions": a["n_transactions"],
                "why_flagged": a["reason"],
            } for a in alerts]
    return out


def build_facts(company_code: str, inv: dict) -> dict:
    """The only information the model is given."""
    month, year = inv.get("publish_month", ""), str(inv.get("publish_year", ""))
    invoice_month = None
    if month in MONTHS and year.isdigit():
        invoice_month = f"{year}-{MONTHS.index(month) + 1:02d}"
    products = [{
        "product": t["payment_mode"],
        "transactions": t["total_transactions"],
        "transaction_value_pkr": round(t["total_amount"], 2),
        "charges_pkr_incl_fed": round(t["total_charged"], 2),
    } for t in inv.get("transactions", [])]
    facts = {
        "company_name": inv.get("company_name"),
        "company_code": company_code,
        "invoice_month": f"{month} {year}".strip(),
        "total_due_pkr": round(inv.get("total_charged") or 0, 2),
        "products": products,
        "payment_terms": "Payment within three working days; if there is no response, "
                         "the amount will be recovered from the company's account.",
        "sender": "SmartBill",
    }
    facts.update(ml_context(company_code, invoice_month))
    return facts


# ------------------------------------------------------------------- the LLM
SYSTEM_PROMPT = """You write short, professional invoice emails for a bank's cash management team.
Rules:
- Use ONLY the facts in the JSON you are given. Never invent numbers, dates, names or products.
- Write numbers exactly as they appear in the facts, with thousands separators (e.g. 1,234,567.89).
- Start with "Dear Sir/Madam,". End with "Kind regards," and the sender on the next line.
- Say the invoice for the month is attached and state the total amount due in PKR.
- Briefly summarise activity per product (transactions and charges).
- If a customer segment or monthly growth is given, add one friendly sentence about their usage.
- Include the payment terms.
- Plain text only: no markdown, no bullet symbols, no subject line. Under 180 words."""

# The anomaly rule is added only when alerts exist. With a conditional rule
# ("if unusual transactions are listed...") always present, small models tend to
# invent an unusual transaction even when the facts contain none.
RULE_WITH_ALERTS = ("- The facts list unusual transactions. Politely ask the company to confirm them, "
                    "giving the date, product and amount of each, exactly as listed.")
RULE_NO_ALERTS = ("- No unusual transactions were found this month. Do NOT mention unusual, "
                  "suspicious or flagged transactions, and do not ask the company to confirm any.")


def system_prompt(facts: dict) -> str:
    rule = RULE_WITH_ALERTS if facts.get("unusual_transactions") else RULE_NO_ALERTS
    return SYSTEM_PROMPT + "\n" + rule


def _fmt(facts: dict) -> str:
    """Pre-format numbers so the model can copy them instead of calculating."""
    def walk(o):
        if isinstance(o, dict):
            return {k: walk(v) for k, v in o.items()}
        if isinstance(o, list):
            return [walk(v) for v in o]
        if isinstance(o, float):
            return f"{o:,.2f}" if abs(o) >= 100 else f"{o:g}"
        if isinstance(o, int) and not isinstance(o, bool):
            return f"{o:,}"
        return o
    return json.dumps(walk(facts), indent=2, ensure_ascii=False)


def ask_ollama(facts: dict, previous: str | None = None, problems: list[str] | None = None) -> str:
    """Ask the model for a draft. With ``previous``/``problems`` it is asked to correct its last draft."""
    messages = [
        {"role": "system", "content": system_prompt(facts)},
        {"role": "user", "content": "Facts:\n" + _fmt(facts) + "\n\nWrite the email body."},
    ]
    if previous is not None:
        messages += [
            {"role": "assistant", "content": previous},
            {"role": "user", "content": "Your draft contains these numbers, which are NOT in the facts: "
                                        + ", ".join(problems or []) + ". Rewrite the email using only "
                                        "numbers that appear in the facts, and remove any sentence you "
                                        "cannot support with the facts."},
        ]
    resp = requests.post(f"{OLLAMA_URL}/api/chat", timeout=OLLAMA_TIMEOUT, json={
        "model": OLLAMA_MODEL,
        "stream": False,
        "options": {"temperature": 0.2},
        "messages": messages,
    })
    if resp.status_code == 404:
        raise RuntimeError(f"Ollama model '{OLLAMA_MODEL}' is not installed. Run:  ollama pull {OLLAMA_MODEL}")
    resp.raise_for_status()
    return resp.json()["message"]["content"].strip()


# ------------------------------------------------------------- number check
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _numbers_in(facts) -> set[float]:
    found = set()
    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, (int, float)) and not isinstance(o, bool):
            found.add(round(float(o), 2))
        elif isinstance(o, str):
            for m in _NUM.findall(o):
                found.add(round(float(m.replace(",", "")), 2))
    walk(facts)
    return found


def unsupported_numbers(draft: str, facts: dict) -> list[str]:
    """Numbers in the draft that are not in the facts (small numbers such as days are allowed)."""
    known = _numbers_in(facts)
    bad = []
    for raw in _NUM.findall(draft):
        value = float(raw.replace(",", "").rstrip("."))
        if value <= 31:          # days, 'three working days', list numbering
            continue
        if any(abs(value - k) <= max(0.011, abs(k) * 0.0005) for k in known):
            continue              # same number, allowing for rounding
        bad.append(raw)
    return sorted(set(bad), key=draft.index)


# Sentences about flagged transactions, used when the month has no alerts.
_ALERT_WORDS = re.compile(r"\b(unusual|suspicious|anomal\w*|flagged)\b", re.IGNORECASE)
_SENTENCE = re.compile(r"[^.!?\n]*(?:[.!?]+|$)")


def remove_unfounded_alerts(draft: str, facts: dict) -> str:
    """If the facts hold no unusual transactions, drop any sentence that claims there are some.

    The prompt already forbids this; this is a deterministic backstop, because an
    invented 'please confirm this transaction' line must never reach a customer.
    """
    if facts.get("unusual_transactions"):
        return draft
    kept_lines = []
    for line in draft.split("\n"):
        sentences = [s for s in _SENTENCE.findall(line) if s.strip()]
        kept = [s for s in sentences if not _ALERT_WORDS.search(s)]
        if sentences and not kept:
            continue                                  # the whole line was about alerts
        kept_lines.append("".join(kept).strip() if len(kept) != len(sentences) else line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept_lines)).strip()


def write_draft(facts: dict, ask=None) -> tuple[str, list[str]]:
    """Draft, check, and if needed ask the model once to correct itself.

    Returns the draft and the numbers still not supported by the facts, which the
    email dialog shows as a warning for the person reviewing it.
    """
    ask = ask or ask_ollama
    draft = remove_unfounded_alerts(ask(facts), facts)
    bad = unsupported_numbers(draft, facts)
    if bad:
        retry = remove_unfounded_alerts(ask(facts, previous=draft, problems=bad), facts)
        retry_bad = unsupported_numbers(retry, facts)
        if len(retry_bad) < len(bad):
            draft, bad = retry, retry_bad
    return draft, bad


# --------------------------------------------------------------------- view
@custom_login_required
@require_POST
def ai_draft_email(request):
    try:
        data = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid request."}, status=400)
    company_code = (data.get("company_code") or "").strip()
    if not company_code:
        return JsonResponse({"error": "No company selected."}, status=400)

    inv, err = invoice_figures(company_code)
    if err:
        return JsonResponse({"error": err}, status=400)
    facts = build_facts(company_code, inv)

    try:
        draft, bad = write_draft(facts)
    except requests.ConnectionError:
        return JsonResponse({"error": "Ollama is not running. Install it from ollama.com, run "
                                      f"'ollama pull {OLLAMA_MODEL}', then try again."}, status=503)
    except requests.Timeout:
        return JsonResponse({"error": "The AI model took too long to answer. Try again "
                                      "(the first draft is slower while the model loads)."}, status=504)
    except Exception as exc:  # model missing, bad response, ...
        return JsonResponse({"error": f"AI draft failed: {exc}"}, status=502)

    return JsonResponse({
        "message": draft,
        "model": OLLAMA_MODEL,
        "unsupported_numbers": bad,
        "facts": facts,
    })
