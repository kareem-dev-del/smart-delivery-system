from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("lockers", "0011_alter_lockerdevicerequest_operation"),
    ]

    operations = [
        migrations.AlterField(
            model_name="lockerdevicerequest",
            name="operation",
            field=models.CharField(
                choices=[
                    ("deposit_confirmation", "Deposit Confirmation"),
                    ("deposit_scan", "Deposit Scan"),
                    ("pickup_scan", "Pickup Scan"),
                    ("collection_confirmation", "Collection Confirmation"),
                    ("return_scan", "Return Scan"),
                    ("return_confirmation", "Return Confirmation"),
                ],
                max_length=30,
            ),
        ),
    ]
