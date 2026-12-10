from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0183_individual_plans_weeks")]

    operations = [
        migrations.AddField(
            model_name="coachsettings",
            name="standardized_input_enabled",
            field=models.BooleanField(default=False),
        ),
    ]
