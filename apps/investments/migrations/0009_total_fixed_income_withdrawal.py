from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("investments", "0008_investment_purchase_transaction")]

    operations = [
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
                    ("out_total", "Retirada de renda fixa"),
                ],
                max_length=9,
            ),
        ),
        migrations.AddField(
            model_name="fixedincomeentry",
            name="withdrawn_yield_amount",
            field=models.DecimalField(decimal_places=2, default=0, max_digits=14),
        ),
    ]
