from datetime import date
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.transactions.models import Transaction

from .models import Investment


class FixedIncomeTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(email="fixed@example.com")
        self.client.force_authenticate(self.user)
        self.today = timezone.localdate()
        self.list_url = reverse("fixed-income-list")
        self.input = {
            "asset": "CDB do banco",
            "bank": "Banco",
            "product": "cdb",
            "indexer": "cdi",
            "rate": "100",
            "reference_rate": "12",
            "amount": "1000.00",
            "invested_at": self.today - timedelta(days=60),
        }

    def test_estimate_does_not_credit_and_explicit_updates_use_confirmed_amount(self):
        created = self.client.post(self.list_url, self.input)
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["monthly_estimate"], "9.49")
        self.assertEqual(created.data["daily_estimate"], "0.45")
        self.assertEqual(created.data["available_yield"], "0.00")
        self.assertEqual(created.data["balance"], "1000.00")
        movement = Transaction.objects.get(user=self.user)
        self.assertEqual((movement.type, str(movement.amount)), ("expense", "1000.00"))

        entries = reverse("fixed-income-entries", args=[created.data["id"]])
        self.assertEqual(self.client.get(entries).data, [])
        entry = {"kind": "return", "date": self.today, "amount": "5.25"}
        updated = self.client.put(entries, entry)
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.data["balance"], "1005.25")
        self.assertEqual(self.client.put(entries, entry).data["confirmed_yield"], "5.25")

        updated = self.client.put(entries, {**entry, "kind": "principal", "amount": "1200"})
        self.assertEqual(updated.data["amount"], "1200.00")
        self.assertEqual(updated.data["balance"], "1205.25")
        self.assertEqual(len(self.client.get(entries).data), 2)

    def test_withdrawals_use_the_selected_balance_and_are_idempotent(self):
        created = self.client.post(self.list_url, self.input)
        entries = reverse("fixed-income-entries", args=[created.data["id"]])
        profit = {"kind": "return", "date": self.today, "amount": "25.00"}
        self.assertEqual(self.client.put(entries, profit).status_code, 200)

        withdrawal = {"kind": "out_yield", "amount": "10.00", "request_id": uuid4()}
        response = self.client.post(entries, withdrawal)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["available_yield"], "15.00")
        self.assertEqual(response.data["confirmed_yield"], "25.00")
        self.assertEqual(response.data["balance"], "1015.00")

        self.assertEqual(self.client.post(entries, withdrawal).data["balance"], "1015.00")
        self.assertEqual(self.client.post(entries, {**withdrawal, "amount": "5.00"}).status_code, 400)
        excessive = {**withdrawal, "amount": "16.00", "request_id": uuid4()}
        self.assertEqual(self.client.post(entries, excessive).status_code, 400)

        withdrawal.update(kind="out_base", amount="1000.00", request_id=uuid4())
        response = self.client.post(entries, withdrawal)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["amount"], "0.00")
        self.assertEqual(response.data["balance"], "15.00")

        withdrawal.update(kind="out_yield", amount="15.00", request_id=uuid4())
        response = self.client.post(entries, withdrawal)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["balance"], "0.00")

        history = self.client.get(entries).data
        self.assertEqual(len(history), 4)
        self.assertEqual(len({entry["id"] for entry in history}), 4)
        credited = Transaction.objects.filter(user=self.user, type="income")
        self.assertEqual(credited.count(), 3)
        self.assertEqual(sum(entry.amount for entry in credited), 1025)

        outsider = get_user_model().objects.create_user(email="withdrawal-outsider@example.com")
        self.client.force_authenticate(outsider)
        self.assertEqual(self.client.post(entries, withdrawal).status_code, 404)

    def test_total_withdrawal_uses_principal_and_remaining_yield(self):
        created = self.client.post(self.list_url, self.input)
        entries = reverse("fixed-income-entries", args=[created.data["id"]])
        daily = {"kind": "return", "date": self.today, "amount": "25.00"}
        self.assertEqual(self.client.put(entries, daily).data["balance"], "1025.00")

        old_withdrawal = {"kind": "out_yield", "amount": "5", "request_id": uuid4()}
        self.assertEqual(self.client.post(entries, old_withdrawal).data["balance"], "1020.00")
        withdrawal = {"kind": "out_total", "amount": "1000.01", "request_id": uuid4()}
        response = self.client.post(entries, withdrawal)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["amount"], "19.99")
        self.assertEqual(response.data["available_yield"], "0.00")
        self.assertEqual(response.data["balance"], "19.99")
        self.assertEqual(self.client.post(entries, withdrawal).data["balance"], "19.99")
        self.assertEqual(self.client.post(entries, {**withdrawal, "amount": "20.00", "request_id": uuid4()}).status_code, 400)

        final = self.client.post(entries, {**withdrawal, "amount": "19.99", "request_id": uuid4()})
        self.assertEqual(final.data["balance"], "0.00")
        self.assertEqual(Transaction.objects.filter(user=self.user, type="income").count(), 3)
        self.assertEqual(sum(entry["kind"] == "out_total" for entry in self.client.get(entries).data), 2)

    def test_monthly_confirmation_replaces_only_its_month_in_balance(self):
        created = self.client.post(self.list_url, self.input)
        entries = reverse("fixed-income-entries", args=[created.data["id"]])
        previous_month = self.today.replace(day=1) - timedelta(days=1)
        earlier = {"kind": "return", "date": previous_month, "amount": "3.00"}
        daily = {"kind": "return", "date": self.today, "amount": "5.00"}
        monthly = {**daily, "kind": "monthly", "amount": "12.00"}

        self.assertEqual(self.client.put(entries, earlier).status_code, 200)
        self.assertEqual(self.client.put(entries, daily).data["balance"], "1008.00")
        confirmed = self.client.put(entries, monthly)
        self.assertEqual(confirmed.status_code, 200, confirmed.data)
        self.assertEqual(confirmed.data["confirmed_yield"], "15.00")
        self.assertEqual(confirmed.data["balance"], "1015.00")
        self.assertEqual(self.client.put(entries, {**daily, "amount": "6.00"}).data["balance"], "1015.00")
        self.assertEqual(self.client.put(entries, monthly).data["balance"], "1015.00")
        self.assertEqual(self.client.get(self.list_url).data[0]["balance"], "1015.00")

        history = self.client.get(entries).data
        self.assertEqual(len(history), 3)
        self.assertIn("6.00", [entry["amount"] for entry in history if entry["kind"] == "return"])

        withdrawal = {"kind": "out_yield", "amount": "16.00", "request_id": uuid4()}
        self.assertEqual(self.client.post(entries, withdrawal).status_code, 400)
        updated = self.client.post(entries, {**withdrawal, "amount": "15.00"})
        self.assertEqual(updated.data["balance"], "1000.00")

    def test_monthly_confirmation_rolls_back_if_resulting_balance_is_negative(self):
        created = self.client.post(self.list_url, self.input)
        entries = reverse("fixed-income-entries", args=[created.data["id"]])
        daily = {"kind": "return", "date": self.today, "amount": "5.00"}
        self.assertEqual(self.client.put(entries, daily).status_code, 200)
        invalid = {**daily, "kind": "monthly", "amount": "-1000.01"}
        self.assertEqual(self.client.put(entries, invalid).status_code, 400)
        self.assertEqual(len(self.client.get(entries).data), 1)
        self.assertEqual(self.client.get(self.list_url).data[0]["balance"], "1005.00")

    def test_treasury_maturity_and_existing_records_are_scoped_to_the_owner(self):
        legacy = Investment.objects.create(
            user=self.user,
            type=Investment.Type.TREASURY,
            asset="Tesouro Selic 2030",
            amount="500",
            invested_at=self.today,
            maturity_date=self.today + timedelta(days=1000),
        )
        other_user = get_user_model().objects.create_user(email="other-fixed@example.com")
        Investment.objects.create(
            user=other_user,
            type=Investment.Type.FIXED,
            asset="Outro",
            amount="500",
            invested_at=self.today,
        )
        rows = self.client.get(self.list_url).data
        self.assertEqual([row["id"] for row in rows], [legacy.pk])
        self.assertIsNone(rows[0]["monthly_estimate"])
        data = {**self.input, "product": "tesouro_selic", "indexer": "selic", "rate": "0.1"}
        self.assertEqual(self.client.post(self.list_url, data).status_code, 400)
        saved = self.client.put(
            reverse("fixed-income-detail", args=[legacy.pk]),
            {**data, "maturity_date": legacy.maturity_date},
        )
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertIsNotNone(saved.data["monthly_estimate"])
        self.client.force_authenticate(other_user)
        url = reverse("fixed-income-entries", args=[legacy.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.put(url, {}).status_code, 404)

    @patch("apps.investments.fixed_income.timezone.localdate")
    @patch("apps.investments.fixed_income.urlopen")
    def test_bcb_cdi_rate_is_annualized_and_cached(self, fetch, localdate):
        localdate.return_value = date(2026, 12, 7)
        cache.clear()
        self.addCleanup(cache.clear)
        fetch.return_value.__enter__.return_value.read.return_value = (
            b'[{"data":"04/12/2026","valor":"0.050788"}]'
        )
        url = reverse("fixed-income-reference", args=["cdi"])
        expected = {"date": "2026-12-04", "rate": "13.6500"}
        self.assertEqual(self.client.get(url).data, expected)
        self.assertEqual(self.client.get(url).data, expected)
        fetch.assert_called_once()


    @patch("apps.investments.fixed_income.timezone.localdate", return_value=date(2026, 12, 7))
    @patch("apps.investments.fixed_income.urlopen")
    def test_bcb_reference_ignores_future_observations(self, fetch, _localdate):
        cache.clear()
        self.addCleanup(cache.clear)
        fetch.return_value.__enter__.return_value.read.return_value = (
            b'[{"data":"09/12/2026","valor":"14.00"},'
            b'{"data":"04/12/2026","valor":"13.75"},'
            b'{"data":"03/12/2026","valor":"13.75"}]'
        )

        response = self.client.get(reverse("fixed-income-reference", args=["selic"]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {"date": "2026-12-04", "rate": "13.7500"})
        url = fetch.call_args.args[0]
        self.assertIn("bcdata.sgs.432/dados?", url)
        self.assertIn("dataFinal=07%2F12%2F2026", url)
