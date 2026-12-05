"""Email a company's invoice PDF from the PDF Generation page.

The attachment is built with the same invoice_data and generate_pdf calls as
Download PDF, so it is identical to the downloaded file. Mail settings come
from environment variables (see settings.py); without an SMTP password, Django's
file backend writes each email to sent_emails/ instead.
"""
import json

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.validators import validate_email
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from .emailPDF import generate_pdf
from .views import custom_login_required, invoice_data


def _render_invoice_pdf(company_code):
    """Return (pdf_bytes, filename, error)."""
    try:
        data, error, _ = invoice_data(company_code)
        if error:
            return None, None, error
        return generate_pdf(**data), f"Invoice_{company_code}.pdf", None
    except Exception as exc:
        return None, None, f"Could not generate the invoice: {exc}"


@custom_login_required
@require_POST
def email_invoice(request):
    try:
        data = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid request."}, status=400)

    company_code = (data.get("company_code") or "").strip()
    recipients = [e.strip() for e in (data.get("to") or "").replace(";", ",").split(",") if e.strip()]
    cc = [e.strip() for e in (data.get("cc") or "").replace(";", ",").split(",") if e.strip()]
    subject = (data.get("subject") or "").strip() or f"AT Commission Charges Invoice - {company_code}"
    message = (data.get("message") or "").strip()

    if not company_code:
        return JsonResponse({"error": "No company selected."}, status=400)
    if not recipients:
        return JsonResponse({"error": "Please enter the company's email address."}, status=400)
    for addr in recipients + cc:
        try:
            validate_email(addr)
        except ValidationError:
            return JsonResponse({"error": f"'{addr}' is not a valid email address."}, status=400)

    pdf, filename, err = _render_invoice_pdf(company_code)
    if err:
        return JsonResponse({"error": err}, status=400)

    email = EmailMessage(subject=subject, body=message, from_email=settings.DEFAULT_FROM_EMAIL,
                         to=recipients, cc=cc, reply_to=[settings.DEFAULT_FROM_EMAIL])
    email.attach(filename, pdf, "application/pdf")
    try:
        email.send(fail_silently=False)
    except Exception as exc:  # SMTP/auth/network problems -> readable message in the UI
        return JsonResponse({"error": f"Email could not be sent: {exc}"}, status=502)

    if settings.EMAIL_BACKEND.endswith("filebased.EmailBackend"):
        return JsonResponse({"status": "saved", "message":
                             f"SMTP is not configured, so the email was saved to the "
                             f"'{settings.EMAIL_FILE_PATH.name}' folder instead of being sent."})
    return JsonResponse({"status": "sent", "message": f"Invoice emailed to {', '.join(recipients)}."})
