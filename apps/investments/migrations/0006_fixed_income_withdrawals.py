from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("investments", "0005_fixedincomeentry_and_more")]

    operations = [
        migrations.RemoveConstraint("investment", "investment_amount_positive"),
        migrations.AddConstraint(
            model_name="investment",
            constraint=models.CheckConstraint(
                condition=models.Q(amount__gt=0) | models.Q(amount=0, type__in=("fixed", "treasury")),
                name="investment_amount_valid",
            ),
        ),
        migrations.RemoveConstraint("fixedincomeentry", "fixed_income_entry_per_day"),
        migrations.AlterField(
            model_name="fixedincomeentry",
            name="kind",
            field=models.CharField(
                choices=[
                    ("return", "Rendimento diário"),
                    ("monthly", "Rendimento mensal"),
                    ("principal", "Atualização do valor aplicado"),
                    ("out_base", "Retirada do valor aplicado"),
                    ("out_yield", "Retirada de rendimento"),
                ],
                max_length=9,
            ),
        ),
        migrations.AddField(
            model_name="fixedincomeentry",
            name="request_id",
            field=models.UUIDField(null=True, editable=False),
        ),
        migrations.AddConstraint(
            model_name="fixedincomeentry",
            constraint=models.UniqueConstraint(
                fields=("investment", "kind", "date"),
                condition=models.Q(kind__in=("return", "monthly", "principal")),
                name="fixed_income_entry_per_day",
            ),
        ),
        migrations.AddConstraint(
            model_name="fixedincomeentry",
            constraint=models.UniqueConstraint(
                fields=("investment", "request_id"), name="fixed_income_request_per_investment"
            ),
        ),
    ]
