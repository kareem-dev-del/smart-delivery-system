import json
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.core.mail import get_connection
from django.db.models import Count
from django.utils import timezone

from notifications.models import NotificationOutbox, PushDevice


class Command(BaseCommand):
    help = (
        "Check notification email/push configuration, outbox backlog, and "
        "optionally probe the configured email provider and Redis without sending messages."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--probe-connections",
            action="store_true",
            help="Probe the configured email provider and Redis without sending messages.",
        )

    def handle(self, *args, **options):
        checks = []
        firebase_project_id = self._check_firebase(checks)
        self._check_email(checks)
        self._check_devices(checks)
        self._report_outbox(checks)

        if options["probe_connections"]:
            if settings.EMAIL_BACKEND == "notifications.email_backends.BrevoEmailBackend":
                self._probe_brevo_api(checks)
            else:
                self._probe_smtp(checks)
            self._probe_redis(checks)
            self._probe_celery_worker(checks)

        for label, passed, detail in checks:
            style = self.style.SUCCESS if passed else self.style.ERROR
            self.stdout.write(style(f"[{ 'PASS' if passed else 'FAIL' }] {label}: {detail}"))

        if firebase_project_id:
            self.stdout.write(f"Firebase service-account project: {firebase_project_id}")

        failures = [label for label, passed, _ in checks if not passed]
        if failures:
            raise CommandError(
                "Notification checks failed: " + ", ".join(failures)
            )
        self.stdout.write(self.style.SUCCESS("Notification configuration checks passed."))

    def _check_firebase(self, checks):
        raw = (settings.FIREBASE_SERVICE_ACCOUNT_JSON or "").strip()
        if not raw:
            checks.append(("Firebase service account", False, "FIREBASE_SERVICE_ACCOUNT_JSON is empty"))
            return ""
        try:
            service_account = json.loads(raw)
            project_id = service_account.get("project_id", "")
            if not project_id or not service_account.get("private_key"):
                raise ValueError("service account is missing project_id or private_key")
            from firebase_admin import credentials

            credentials.Certificate(service_account)
        except Exception as error:
            checks.append(("Firebase service account", False, f"invalid JSON/credentials: {error}"))
            return ""

        checks.append(("Firebase service account", True, "JSON credentials are present and parseable"))
        return project_id

    def _check_email(self, checks):
        backend_is_smtp = settings.EMAIL_BACKEND == "django.core.mail.backends.smtp.EmailBackend"
        backend_is_brevo_api = settings.EMAIL_BACKEND == "notifications.email_backends.BrevoEmailBackend"
        if backend_is_brevo_api:
            sender_is_public = ".local" not in settings.DEFAULT_FROM_EMAIL.lower()
            complete = bool(
                settings.BREVO_API_KEY
                and settings.DEFAULT_FROM_EMAIL
                and sender_is_public
            )
            if complete:
                detail = "Brevo HTTPS API configured; API key is not displayed"
            else:
                missing = []
                if not settings.BREVO_API_KEY:
                    missing.append("BREVO_API_KEY")
                if not settings.DEFAULT_FROM_EMAIL or not sender_is_public:
                    missing.append("verified public DEFAULT_FROM_EMAIL")
                detail = "missing: " + ", ".join(missing)
            checks.append(("Brevo API configuration", complete, detail))
            return

        complete = all(
            (
                settings.EMAIL_HOST,
                settings.EMAIL_HOST_USER,
                settings.EMAIL_HOST_PASSWORD,
                settings.DEFAULT_FROM_EMAIL,
            )
        ) and ".local" not in settings.DEFAULT_FROM_EMAIL.lower()
        passed = backend_is_smtp and complete
        if passed:
            detail = f"SMTP configured for {settings.EMAIL_HOST}:{settings.EMAIL_PORT}; credentials are not displayed"
        elif not backend_is_smtp:
            detail = f"EMAIL_BACKEND is {settings.EMAIL_BACKEND}; real delivery needs Django SMTP backend"
        else:
            missing = [
                name
                for name, value in (
                    ("EMAIL_HOST", settings.EMAIL_HOST),
                    ("EMAIL_HOST_USER", settings.EMAIL_HOST_USER),
                    ("EMAIL_HOST_PASSWORD", settings.EMAIL_HOST_PASSWORD),
                    ("DEFAULT_FROM_EMAIL", settings.DEFAULT_FROM_EMAIL),
                )
                if not value
            ]
            if ".local" in settings.DEFAULT_FROM_EMAIL.lower():
                missing.append("verified public DEFAULT_FROM_EMAIL")
            detail = "missing: " + ", ".join(missing)
        checks.append(("SMTP configuration", passed, detail))

    def _check_devices(self, checks):
        all_devices = PushDevice.objects.count()
        courier_devices = PushDevice.objects.filter(
            user__profile__role="courier",
        ).count()
        checks.append(
            (
                "Registered push devices",
                all_devices > 0,
                f"{all_devices} total device(s), {courier_devices} courier device(s)",
            )
        )

    def _report_outbox(self, checks):
        failed_count = NotificationOutbox.objects.filter(
            status=NotificationOutbox.Status.FAILED,
        ).count()
        checks.append(
            (
                "Outbox terminal failures",
                failed_count == 0,
                f"{failed_count} failed event(s); inspect the last error below",
            )
        )
        stale_before = timezone.now() - timedelta(minutes=5)
        stale_queued = NotificationOutbox.objects.filter(
            status=NotificationOutbox.Status.QUEUED,
            queued_at__lt=stale_before,
        ).count()
        stale_processing = NotificationOutbox.objects.filter(
            status=NotificationOutbox.Status.PROCESSING,
            started_at__lt=stale_before,
        ).count()
        stale_count = stale_queued + stale_processing
        checks.append(
            (
                "Outbox stale-event recovery",
                stale_count == 0,
                f"{stale_count} queued/processing event(s) older than 5 minutes; confirm Beat and worker logs"
                if stale_count
                else "no stuck queued/processing events",
            )
        )
        summary = NotificationOutbox.objects.values("channel", "status").annotate(
            count=Count("id")
        ).order_by("channel", "status")
        if not summary:
            self.stdout.write("Outbox: no delivery events yet.")
            return
        self.stdout.write("Outbox event counts:")
        for row in summary:
            self.stdout.write(
                f"  {row['channel']} / {row['status']}: {row['count']}"
            )

        oldest_pending = (
            NotificationOutbox.objects.filter(
                status=NotificationOutbox.Status.PENDING,
                available_at__lte=timezone.now(),
            )
            .order_by("available_at")
            .values_list("created_at", flat=True)
            .first()
        )
        if oldest_pending:
            age = timezone.now() - oldest_pending
            age_seconds = int(age.total_seconds())
            self.stdout.write(f"Oldest due pending event age: {age_seconds} seconds")
            checks.append(
                (
                    "Outbox dispatcher activity",
                    age_seconds < 180,
                    "due pending events are being dispatched"
                    if age_seconds < 180
                    else "due events are over 3 minutes old; confirm Celery Beat is running",
                )
            )

        latest_failure = (
            NotificationOutbox.objects.filter(status=NotificationOutbox.Status.FAILED)
            .exclude(last_error="")
            .order_by("-updated_at")
            .values_list("channel", "last_error")
            .first()
        )
        if latest_failure:
            self.stdout.write(
                self.style.ERROR(
                    f"Latest terminal failure ({latest_failure[0]}): {latest_failure[1]}"
                )
            )

    def _probe_smtp(self, checks):
        try:
            connection = get_connection(fail_silently=False)
            connection.open()
            connection.close()
        except Exception as error:
            checks.append(("SMTP connection probe", False, str(error)[:500]))
        else:
            checks.append(("SMTP connection probe", True, "SMTP connection opened and closed; no email was sent"))

    def _probe_brevo_api(self, checks):
        try:
            from notifications.email_backends import BrevoEmailBackend

            BrevoEmailBackend().check_connection()
        except Exception as error:
            checks.append(("Brevo API probe", False, str(error)[:500]))
        else:
            checks.append(("Brevo API probe", True, "HTTPS API and credentials verified; no email was sent"))

    def _probe_redis(self, checks):
        try:
            from config.celery import app

            with app.connection_for_read() as connection:
                connection.ensure_connection(max_retries=1)
        except Exception as error:
            checks.append(("Celery broker probe", False, str(error)[:500]))
        else:
            checks.append(("Celery broker probe", True, "broker connection succeeded"))

    def _probe_celery_worker(self, checks):
        try:
            from config.celery import app

            inspector = app.control.inspect(timeout=3)
            workers = inspector.ping() or {}
            registered = inspector.registered() or {}
            required_tasks = {
                "notifications.tasks.process_notification_outbox_event_task",
                "notifications.tasks.dispatch_notification_outbox_task",
                "notifications.tasks.deliver_notification_email_task",
                "notifications.tasks.deliver_notification_push_task",
            }
            worker_tasks = set().union(
                *(set(task_names) for task_names in registered.values())
            ) if registered else set()
            missing = required_tasks - worker_tasks
            if not workers:
                checks.append(("Celery worker", False, "no worker replied to ping"))
            elif missing:
                checks.append(
                    (
                        "Celery worker tasks",
                        False,
                        "worker is missing: " + ", ".join(sorted(missing)),
                    )
                )
            else:
                checks.append(
                    (
                        "Celery worker",
                        True,
                        f"{len(workers)} worker(s) replied and notification tasks are registered",
                    )
                )
        except Exception as error:
            checks.append(("Celery worker probe", False, str(error)[:500]))
