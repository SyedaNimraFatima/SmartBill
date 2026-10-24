"""python manage.py send_test_email you@example.com

Sends one short email using the current mail settings and explains the most
common Gmail errors, so email can be checked before sending real invoices.
"""
from django.conf import settings
from django.core.mail import EmailMessage
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Send a test email to check the SMTP / Gmail settings."

    def add_arguments(self, parser):
        parser.add_argument("to", help="address to send the test email to")

    def handle(self, *args, **o):
        backend = settings.EMAIL_BACKEND.rsplit(".", 2)[-2]
        self.stdout.write(f"Backend : {backend}")
        self.stdout.write(f"From    : {settings.DEFAULT_FROM_EMAIL}")
        if backend == "filebased":
            self.stdout.write(self.style.WARNING(
                "No EMAIL_HOST_PASSWORD found, so emails are only saved to the sent_emails folder.\n"
                "Create a .env file next to manage.py and add your Gmail App Password."))
            return
        self.stdout.write(f"Server  : {settings.EMAIL_HOST}:{settings.EMAIL_PORT} (TLS={settings.EMAIL_USE_TLS})")
        self.stdout.write(f"Login   : {settings.EMAIL_HOST_USER}")
        msg = EmailMessage("SmartBill test email",
                           "If you can read this, SmartBill can send invoice emails.",
                           settings.DEFAULT_FROM_EMAIL, [o["to"]])
        try:
            msg.send(fail_silently=False)
        except Exception as exc:
            text = str(exc)
            hint = ""
            if "535" in text or "Username and Password not accepted" in text:
                hint = ("\nGmail rejected the login. Use an App Password (not your normal password), "
                        "make sure 2-Step Verification is on, and that EMAIL_HOST_USER is the same Gmail account.")
            elif any(k in text.lower() for k in ("timed out", "getaddrinfo", "refused", "unreachable")):
                hint = "\nCould not reach the mail server - check the internet connection or a firewall/VPN."
            raise CommandError(f"Sending failed: {text}{hint}")
        self.stdout.write(self.style.SUCCESS(f"Sent. Check the inbox (and spam folder) of {o['to']}."))
