from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("notifications", "0005_pushdevice")]

    operations = [
        migrations.AddField(
            model_name="notification",
            name="sms_delivery_status",
            field=models.CharField(
                choices=[
                    ("pending", "Pending"),
                    ("sent", "Accepted by provider"),
                    ("failed", "Failed"),
                    ("skipped", "Skipped"),
                ],
                default="skipped",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="notification",
            name="sms_delivery_attempts",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="notification",
            name="sms_sent_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="notification",
            name="sms_delivery_error",
            field=models.TextField(blank=True),
        ),
    ]
