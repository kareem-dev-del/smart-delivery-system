from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from notifications.models import NotificationOutbox
from notifications.tasks import dispatch_notification_outbox_task


class Command(BaseCommand):
    help = "Requeue one terminally failed notification outbox event after fixing its cause."

    def add_arguments(self, parser):
        parser.add_argument("event_id", type=int)

    def handle(self, *args, **options):
        event_id = options["event_id"]
        with transaction.atomic():
            try:
                event = NotificationOutbox.objects.select_for_update().get(
                    pk=event_id,
                )
            except NotificationOutbox.DoesNotExist as error:
                raise CommandError(f"Outbox event {event_id} does not exist.") from error

            if event.status != NotificationOutbox.Status.FAILED:
                raise CommandError(
                    f"Outbox event {event_id} is {event.status}; only failed events can be retried."
                )

            event.status = NotificationOutbox.Status.PENDING
            event.attempts = 0
            event.available_at = timezone.now()
            event.processed_at = None
            event.queued_at = None
            event.started_at = None
            event.last_error = "Manually requeued after operator review."
            event.save(
                update_fields=(
                    "status",
                    "attempts",
                    "available_at",
                    "processed_at",
                    "queued_at",
                    "started_at",
                    "last_error",
                    "updated_at",
                )
            )

        dispatch_notification_outbox_task.delay()
        self.stdout.write(
            self.style.SUCCESS(f"Outbox event {event_id} was queued for retry.")
        )
