import json
from email.utils import parseaddr
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend


BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"
BREVO_ACCOUNT_URL = "https://api.brevo.com/v3/account"


class BrevoAPIError(RuntimeError):
    pass


class BrevoEmailBackend(BaseEmailBackend):
    """Django email backend that sends transactional mail through Brevo HTTPS API."""

    def _request(self, url, *, method="GET", payload=None):
        api_key = settings.BREVO_API_KEY
        if not api_key:
            raise BrevoAPIError("BREVO_API_KEY is not configured.")

        headers = {"accept": "application/json", "api-key": api_key}
        body = None
        if payload is not None:
            headers["content-type"] = "application/json"
            body = json.dumps(payload).encode("utf-8")

        request = Request(url, data=body, headers=headers, method=method)
        try:
            with urlopen(request, timeout=settings.BREVO_API_TIMEOUT) as response:
                response_body = response.read()
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:1000]
            raise BrevoAPIError(
                f"Brevo API returned HTTP {error.code}: {detail or error.reason}"
            ) from error
        except (URLError, TimeoutError, OSError) as error:
            raise BrevoAPIError(f"Brevo API connection failed: {error}") from error

        if response_body:
            try:
                return json.loads(response_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return {}
        return {}

    def check_connection(self):
        """Verify HTTPS reachability and the API key without sending an email."""
        self._request(BREVO_ACCOUNT_URL)
        return True

    def send_messages(self, email_messages):
        sent = 0
        for message in email_messages:
            try:
                self._request(
                    BREVO_API_URL,
                    method="POST",
                    payload=self._message_payload(message),
                )
            except Exception:
                if not self.fail_silently:
                    raise
            else:
                sent += 1
        return sent

    def _message_payload(self, message):
        sender_name, sender_email = parseaddr(
            message.from_email or settings.DEFAULT_FROM_EMAIL
        )
        if not sender_email:
            raise BrevoAPIError("DEFAULT_FROM_EMAIL must contain a valid sender email.")

        recipients = []
        for address in message.to:
            name, email = parseaddr(address)
            if email:
                recipient = {"email": email}
                if name:
                    recipient["name"] = name
                recipients.append(recipient)
        if not recipients:
            raise BrevoAPIError("Transactional email has no valid recipient.")

        html_content = next(
            (
                content
                for content, mimetype in reversed(message.alternatives)
                if mimetype == "text/html"
            ),
            None,
        )
        payload = {
            "sender": {"email": sender_email},
            "to": recipients,
            "subject": message.subject,
        }
        if sender_name:
            payload["sender"]["name"] = sender_name
        if html_content is not None:
            payload["htmlContent"] = html_content
        else:
            payload["textContent"] = message.body
        return payload
