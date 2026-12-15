from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0185_remove_standardized_input_preference")]

    operations = [
        migrations.AddField(
            model_name="coachsettings", name="zone_adjustments_enabled",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="athlete", name="temporary_zone_adjustment",
            field=models.JSONField(default=dict, blank=True),
        ),
    ]
