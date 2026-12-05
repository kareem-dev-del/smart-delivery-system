from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("orders", "0010_orderitem_pickup_location_snapshot"),
    ]

    operations = [
        migrations.AlterField(
            model_name="qrtoken",
            name="purpose",
            field=models.CharField(
                choices=[
                    ("customer_pickup", "Customer Pickup"),
                    ("courier_return", "Courier Return"),
                    ("courier_deposit", "Courier Deposit"),
                ],
                default="customer_pickup",
                max_length=20,
            ),
        ),
    ]
