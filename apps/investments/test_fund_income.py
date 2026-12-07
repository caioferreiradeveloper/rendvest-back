from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.transactions.models import Transaction

from .models import Investment


class FundIncomeTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(email="fii-income@example.com")
        self.client.force_authenticate(self.user)
        self.today = timezone.localdate()
        Investment.objects.create(
            user=self.user, type=Investment.Type.FII, asset="MXRF11", amount="100", quantity=10,
            invested_at=self.today - timedelta(days=30),
        )
        self.url = reverse("investment-fund-income", args=["mxrf11"])
        self.entry = {"month": self.today.strftime("%Y-%m"), "amount": "10.30"}

    def test_confirmation_is_final_and_credits_one_transaction(self):
        self.assertEqual(self.client.get(self.url).data, [])
        self.assertFalse(Transaction.objects.filter(user=self.user).exists())
        payload = {**self.entry, "received_on": self.today.isoformat()}
        self.assertEqual(self.client.put(self.url, payload).status_code, 200)
        self.assertEqual(self.client.put(self.url, payload).status_code, 200)
        correction = {**payload, "amount": "10.50"}
        self.assertEqual(self.client.put(self.url, correction).status_code, 409)
        self.assertEqual(self.client.get(self.url).data, [self.entry])
        movement = Transaction.objects.get(user=self.user)
        self.assertEqual((movement.type, str(movement.amount)), ("income", "10.30"))
        self.assertEqual(timezone.localdate(movement.occurred_at), self.today)
        self.assertTrue(movement.investment_generated)
        update = reverse("transactions:transaction-update", args=[movement.pk])
        delete = reverse("transactions:transaction-delete", args=[movement.pk])
        self.assertEqual(self.client.patch(update, {"amount": "20"}).status_code, 400)
        self.assertEqual(self.client.delete(delete).status_code, 400)

    def test_future_and_invalid_amount_are_rejected(self):
        next_month = (self.today.replace(day=28) + timedelta(days=4)).replace(day=1)
        for entry in (
            {**self.entry, "month": next_month.strftime("%Y-%m")},
            {**self.entry, "month": date(2000, 1, 1).strftime("%Y-%m")},
            {**self.entry, "amount": "0"},
        ):
            self.assertEqual(self.client.put(self.url, entry).status_code, 400)
        self.assertEqual(self.client.get(self.url).data, [])

    def test_history_is_private_even_for_the_same_fund(self):
        self.assertEqual(self.client.put(self.url, self.entry).status_code, 200)
        outsider = get_user_model().objects.create_user(email="fii-outsider@example.com")
        self.client.force_authenticate(outsider)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        Investment.objects.create(
            user=outsider, type=Investment.Type.FII, asset="MXRF11", amount="100", quantity=10,
            invested_at=self.today,
        )
        self.assertEqual(self.client.get(self.url).data, [])
