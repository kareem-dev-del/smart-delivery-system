# Notification delivery channels

SmartDrop stores in-app notifications and can deliver email, push notifications, and transactional SMS. For customers, one transactional email is queued only when the order becomes `ready_for_pickup`; courier assignment and pickup milestones remain in-app updates. The email goes to the address on the customer's account and includes the status, order reference, locker details when available, and a signed tracking link when a public HTTPS origin is configured. Pickup QR codes and tokens stay inside the app and are never emailed. Re-running a successfully completed email task does not send that same notification again.

Email and push work is recorded as a database outbox event in the same transaction as its in-app notification. A post-commit wake-up queues work immediately; a periodic dispatcher recovers missed queue submissions and retries transient delivery failures up to five times with backoff. Stale queued or processing events are recovered after five minutes. Outbox channel/status/attempt/error details are visible in Django admin under Notification outbox. This is at-least-once delivery: a process crash after a provider accepts a message but before the database records success can still produce a duplicate.

After fixing the recorded cause, an operator can manually requeue a terminal failure with `python manage.py retry_notification_outbox <event_id>`.

Celery Beat must run for scheduled dispatch and recovery. The local Compose setup has a separate `celery-beat` service. For a single low-volume Railway Worker replica, start it with `celery -A config worker --beat --loglevel=INFO --concurrency=1`; before scaling workers horizontally, use a separate single Beat service instead of embedding Beat in every worker replica.

## Email configuration

The local default uses Django's console email backend, which prints messages in the backend logs and does not send them to customers. Configure a Brevo account and verified sender, then choose one delivery method. For Railway, the Brevo HTTPS API works over port 443 and avoids SMTP egress restrictions:

- `EMAIL_BACKEND=notifications.email_backends.BrevoEmailBackend`
- `BREVO_API_KEY` to a Brevo API key (not an SMTP key)
- `DEFAULT_FROM_EMAIL` to the sender address verified in Brevo
- `BREVO_API_TIMEOUT=10` (optional; seconds)

Alternatively, use Brevo SMTP where outbound SMTP is permitted:

- `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`
- `EMAIL_HOST=smtp-relay.brevo.com`, `EMAIL_PORT=587`, and `EMAIL_USE_TLS=True`
- `EMAIL_HOST_USER` to the SMTP login shown in Brevo
- `EMAIL_HOST_PASSWORD` to the Brevo SMTP key (not an API key)
- `DEFAULT_FROM_EMAIL` to the sender address verified in Brevo
- `SMARTDROP_PUBLIC_BASE_URL` to the app's public HTTPS origin to include the tracking link

Set the selected backend and its secrets on both the Railway API and Celery Worker services. Keep credentials out of source control. Restart/redeploy those services after changing these settings. Run `python manage.py check_notification_delivery --probe-connections` in the Worker console to verify provider configuration without sending an email. For the API backend, this validates the API key against Brevo's account endpoint; for SMTP, it opens and closes an SMTP connection. Delivery status `sent` means the provider accepted the email; it does not guarantee delivery to the recipient's inbox.

## Push notification configuration

Set `FIREBASE_SERVICE_ACCOUNT_JSON` on both the Railway API and Celery Worker services. The mobile app must be built with the matching Firebase Android configuration, and the courier must allow SmartDrop notifications in Android settings. A successful `POST /api/notifications/devices/` should return HTTP 200; repeated registration of the same FCM token is supported and moves the token to the currently authenticated account. The Worker logs whether a push was accepted by at least one registered device. A foreground app displays an in-app alert; Android displays the FCM notification when the app is backgrounded or closed.

## Pickup-ready SMS

The SMS includes a short order reference, locker station and address, pickup deadline, a signed public tracking link, and a reminder to show the pickup QR in the app. It never includes the pickup QR token. The public page only exposes order status and locker pickup details; its signed URL expires after seven days by default.

The tracking link is served by the backend at `/track/<signed-token>/`. Set `SMARTDROP_PUBLIC_BASE_URL` to the public HTTPS origin that routes to this backend. Do not use localhost or an untrusted host.

## Twilio configuration

SMS delivery is disabled by default. Enable it only after all required settings are configured in the backend environment (`backend/.env` for local development):

- `SMS_ENABLED=True`
- `TWILIO_ACCOUNT_SID`
- `TWILIO_AUTH_TOKEN`
- Either `TWILIO_MESSAGING_SERVICE_SID` or `TWILIO_FROM_NUMBER`
- `SMARTDROP_PUBLIC_BASE_URL` (must start with `https://`)
- `SMS_DEFAULT_COUNTRY_CODE` (defaults to Egypt's `20`; phone profiles can use E.164 numbers to override it)

Keep credentials out of source control. Configure an approved sender and confirm destination coverage and per-segment costs in the provider account before enabling SMS. Egyptian carrier delivery and sender registration may affect delivery and price.

## Delivery status

The admin Notifications page displays email and SMS status separately. SMS status `sent` means the provider accepted the request; a provider delivery-receipt webhook is not configured, so it does not prove that the handset received it. Missing phone, HTTPS tracking host, or provider configuration is recorded as `skipped` and no SMS is sent.
