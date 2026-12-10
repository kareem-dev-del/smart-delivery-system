from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("notifications", "0007_notificationoutbox"),
    ]

    operations = [
        migrations.AddField(
            model_name="pushdevice",
            name="language_code",
            field=models.CharField(
                choices=[("ar", "Arabic"), ("en", "English")],
                default="ar",
                max_length=2,
            ),
        ),
    ]
