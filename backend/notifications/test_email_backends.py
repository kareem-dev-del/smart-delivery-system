import json
from io import BytesIO
from unittest.mock import patch

from django.core.mail import EmailMultiAlternatives
from django.test import SimpleTestCase, override_settings

from notifications.email_backends import (
    BREVO_ACCOUNT_URL,
    BREVO_API_URL,
    BrevoAPIError,
    BrevoEmailBackend,
)


class BrevoEmailBackendTests(SimpleTestCase):
    @override_settings(
        BREVO_API_KEY="test-api-key",
        BREVO_API_TIMEOUT=5,
        DEFAULT_FROM_EMAIL="SmartDrop <verified@example.com>",
    )
    @patch("notifications.email_backends.urlopen")
    def test_send_messages_posts_transactional_html_to_brevo(self, mocked_urlopen):
        mocked_urlopen.return_value = BytesIO(b'{"messageId":"test-message"}')
        email = EmailMultiAlternatives(
            subject="Parcel ready",
            body="Your parcel is ready.",
            from_email=None,
            to=["Customer <customer@example.com>"],
        )
        email.attach_alternative("<p>Your parcel is ready.</p>", "text/html")

        backend = BrevoEmailBackend()
        sent = backend.send_messages([email])

        self.assertEqual(sent, 1)
        request = mocked_urlopen.call_args.args[0]
        self.assertEqual(request.full_url, BREVO_API_URL)
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.get_header("Api-key"), "test-api-key")
        payload = json.loads(request.data)
        self.assertEqual(payload["sender"], {"email": "verified@example.com", "name": "SmartDrop"})
        self.assertEqual(payload["to"], [{"email": "customer@example.com", "name": "Customer"}])
        self.assertEqual(payload["subject"], "Parcel ready")
        self.assertEqual(payload["htmlContent"], "<p>Your parcel is ready.</p>")

    @override_settings(BREVO_API_KEY="test-api-key", BREVO_API_TIMEOUT=5)
    @patch("notifications.email_backends.urlopen")
    def test_connection_probe_checks_account_endpoint_without_sending(self, mocked_urlopen):
        mocked_urlopen.return_value = BytesIO(b'{"email":"account@example.com"}')

        self.assertTrue(BrevoEmailBackend().check_connection())
        request = mocked_urlopen.call_args.args[0]
        self.assertEqual(request.full_url, BREVO_ACCOUNT_URL)
        self.assertEqual(request.method, "GET")
        self.assertIsNone(request.data)

    @override_settings(BREVO_API_KEY="", BREVO_API_TIMEOUT=5)
    @patch("notifications.email_backends.urlopen")
    def test_missing_api_key_fails_without_network_request(self, mocked_urlopen):
        with self.assertRaisesMessage(BrevoAPIError, "BREVO_API_KEY is not configured"):
            BrevoEmailBackend().check_connection()
        mocked_urlopen.assert_not_called()
