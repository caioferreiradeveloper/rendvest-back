import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("goals", "0001_initial")]

    operations = [
        migrations.CreateModel(
            name="GoalPlanSnapshot",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("assumptions", models.JSONField()),
                ("plan", models.JSONField()),
                ("saved_at", models.DateTimeField(auto_now=True)),
                (
                    "goal",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="plan_snapshot",
                        to="goals.goal",
                    ),
                ),
            ],
        ),
    ]
