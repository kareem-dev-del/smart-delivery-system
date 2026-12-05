from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("orders", "0009_order_courier_picked_up_at"),
    ]

    operations = [
        migrations.AddField(
            model_name="orderitem",
            name="pickup_location_name",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
        migrations.AddField(
            model_name="orderitem",
            name="pickup_location_address",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="orderitem",
            name="pickup_location_latitude",
            field=models.DecimalField(blank=True, decimal_places=6, max_digits=9, null=True),
        ),
        migrations.AddField(
            model_name="orderitem",
            name="pickup_location_longitude",
            field=models.DecimalField(blank=True, decimal_places=6, max_digits=9, null=True),
        ),
    ]
