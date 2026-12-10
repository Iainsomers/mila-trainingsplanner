from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("core", "0184_coachsettings_standardized_input")]

    operations = [
        migrations.RemoveField(
            model_name="coachsettings",
            name="standardized_input_enabled",
        ),
    ]
