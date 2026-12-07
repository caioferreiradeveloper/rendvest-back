import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("investments", "0007_fund_income"),
        ("transactions", "0006_investment_transactions"),
    ]

    operations = [
        migrations.AddField(
            model_name="investment",
            name="purchase_transaction",
            field=models.OneToOneField(
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                to="transactions.transaction",
            ),
        ),
    ]
