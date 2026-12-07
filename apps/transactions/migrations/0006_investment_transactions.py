from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("transactions", "0005_alter_transaction_monthly_settlement")]

    operations = [
        migrations.AddField(
            model_name="transaction",
            name="investment_generated",
            field=models.BooleanField(default=False),
        ),
        migrations.AlterField(
            model_name="transaction",
            name="amount",
            field=models.DecimalField(max_digits=14, decimal_places=2),
        ),
    ]
