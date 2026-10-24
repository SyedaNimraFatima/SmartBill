"""Email a company's invoice PDF straight from the PDF Generation page.

The PDF is produced by the existing ``views.download_pdf`` view, so the email
attachment is byte-for-byte the same file as "Download PDF" - no SQL or PDF
layout is duplicated here.

Mail settings come from environment variables (see settings.py). When no SMTP
password is configured, Django's file backend is used instead and each email is
written to ``sent_emails/`` as an .eml file - handy for demos and testing.
"""
import json

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.validators import validate_email
from django.http import HttpRequest, JsonResponse, QueryDict
from django.views.decorators.http import require_POST

from .views import custom_login_required, download_pdf


def _render_invoice_pdf(company_code):
    """Call the existing download view and return (pdf_bytes, filename) or an error."""
    req = HttpRequest()
    req.method = "GET"
    req.GET = QueryDict(mutable=True)
    req.GET["company_code"] = company_code
    resp = download_pdf(req)
    if resp.status_code != 200 or resp.get("Content-Type") != "application/pdf":
        return None, None, resp.content.decode(errors="ignore") or "Could not generate the invoice."
    return resp.content, f"Invoice_{company_code}.pdf", None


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
