# Utility imports
from decimal import Decimal
from io import StringIO

# Django imports
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

# App imports
from apps.loans.models import Loan, LoanInstallment
from apps.transactions.models import Transaction

# Retrieves the active user model configured in Django
User = get_user_model()


# Test cases for user profile management and authentication
class UserProfileTests(APITestCase):
    
    # Runs before each test to create a user for testing purposes
    def setUp(self):
        self.user = User.objects.create_user(
            email="user@example.com",
            password="SecurePassword123!",
            first_name="Test",
        )

    # Verifies that unauthenticated users cannot access their profile
    def test_profile_requires_authentication(self):
        response = self.client.get(reverse("users:current-user-detail"))
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_user_can_update_own_profile_without_changing_privileges(self):
        self.client.force_authenticate(self.user)
        response = self.client.patch(
            reverse("users:current-user-detail"),
            {"first_name": "Updated", "email": "UPDATED@example.com", "is_staff": True},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Updated")
        self.assertEqual(self.user.email, "updated@example.com")
        self.assertFalse(self.user.is_staff)

    def test_profile_rejects_email_used_by_another_user(self):
        User.objects.create_user(email="taken@example.com")
        self.client.force_authenticate(self.user)
        response = self.client.patch(
            reverse("users:current-user-detail"), {"email": "TAKEN@example.com"}
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "user@example.com")

    def test_password_change_requires_current_password_and_confirmation(self):
        self.client.force_authenticate(self.user)
        url = reverse("users:current-user-password")
        payload = {
            "current_password": "SecurePassword123!",
            "new_password": "DifferentStrongPass456!",
            "confirm_password": "DifferentStrongPass456!",
        }
        for invalid in (
            {"current_password": "incorrect"},
            {"confirm_password": "mismatch"},
            {"new_password": "123", "confirm_password": "123"},
        ):
            response = self.client.post(url, {**payload, **invalid})
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            self.user.refresh_from_db()
            self.assertTrue(self.user.check_password(payload["current_password"]))

        response = self.client.post(url, payload)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(payload["new_password"]))
        self.assertFalse(self.user.check_password(payload["current_password"]))

    # Verifies that user registration is accessible through the users URL namespace
    def test_registration_is_available_under_users_namespace(self):
        response = self.client.post(
            reverse("users:external-user-create"),
            {"email": "new@example.com", "password": "AnotherSecure123!"},
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)


# Test cases for the custom fixture loading management command
class LoadFixturesCommandTests(APITestCase):
    
    # Verifies that fixture loading is repeatable without creating duplicate records
    @override_settings(DEBUG=True)
    def test_load_fixtures_is_repeatable(self):
        call_command("load_fixtures", stdout=StringIO())
        call_command("load_fixtures", stdout=StringIO())

        demo_user = User.objects.get(email="demo@rendvest.local")
        self.assertTrue(demo_user.check_password("RendvestDemo2026!"))
        self.assertEqual(Transaction.objects.filter(user=demo_user).count(), 4)
        loan = Loan.objects.get(user=demo_user)
        self.assertEqual(loan.contracted_amount, Decimal("8000.00"))
        self.assertEqual(loan.iof_amount, Decimal("117.98"))
        self.assertEqual(loan.monthly_interest_percentage, Decimal("8.4500"))
        self.assertEqual(loan.total_with_interest, Decimal("11083.23"))
        self.assertEqual(loan.term_months, 7)
        self.assertEqual(LoanInstallment.objects.filter(loan=loan).count(), 7)

    # Verifies that fixture loading is blocked when Django DEBUG mode is disabled
    @override_settings(DEBUG=False)
    def test_load_fixtures_is_blocked_when_debug_is_disabled(self):
        with self.assertRaises(CommandError):
            call_command("load_fixtures", stdout=StringIO())
