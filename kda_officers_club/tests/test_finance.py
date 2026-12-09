import uuid
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from finance import services as fsvc
from finance.models import Due, Payment, PaymentAdjustment, PaymentCategory
from finance.receipts import amount_in_words, render_receipt_pdf

from .base import PASSWORD, Fixtures


def key():
    return uuid.uuid4().hex


class PaymentServiceTests(Fixtures, TestCase):
    def setUp(self):
        self.build_fixtures()
        self.fee_due = Due.objects.get(member=self.member, category__code="MEMBERSHIP")       # 12,000, partial allowed
        self.reg_due = Due.objects.get(member=self.member, category__code="REGISTRATION")     # 10,000, full only

    def pay(self, amount, due=None, user=None, finalize=True, k=None, method=None, ref=""):
        due = due or self.fee_due
        return fsvc.record_payment(member=self.member, amount=amount, category=due.category, method=method or self.cash,
                                   user=user or self.accounts, idempotency_key=k or key(), due=due, finalize=finalize,
                                   reference_number=ref)

    def test_full_and_partial_payment_balances(self):
        self.pay(5000)
        self.fee_due.refresh_from_db()
        self.assertEqual(self.fee_due.paid_amount, Decimal("5000"))
        self.assertEqual(self.fee_due.balance, Decimal("7000"))
        self.assertEqual(self.fee_due.status, "PARTIAL")
        self.pay(7000)
        self.assertEqual(self.fee_due.balance, 0)
        self.assertEqual(self.fee_due.status, "PAID")
        self.assertEqual(fsvc.member_outstanding(self.member), Decimal("10000"))

    def test_overpayment_rejected(self):
        with self.assertRaises(ValidationError):
            self.pay(12000.01)

    def test_partial_not_allowed_for_registration(self):
        with self.assertRaises(ValidationError):
            self.pay(4000, due=self.reg_due)
        p, _ = self.pay(10000, due=self.reg_due)
        self.assertEqual(p.status, Payment.COMPLETED)

    def test_duplicate_submission_is_idempotent(self):
        k = key()
        p1, created1 = self.pay(3000, k=k)
        p2, created2 = self.pay(3000, k=k)
        self.assertTrue(created1)
        self.assertFalse(created2)
        self.assertEqual(p1.pk, p2.pk)
        self.assertEqual(Payment.objects.filter(member=self.member).count(), 1)

    def test_reference_required_for_cheque(self):
        with self.assertRaises(ValidationError):
            self.pay(1000, method=self.cheque)
        p, _ = self.pay(1000, method=self.cheque, ref="CHQ-123")
        self.assertEqual(p.reference_number, "CHQ-123")

    def test_pending_then_finalise_by_accounts_issues_receipt(self):
        p, _ = self.pay(2000, user=self.membership_officer, finalize=False)
        self.assertEqual(p.status, Payment.PENDING)
        self.assertFalse(p.receipt_number)
        with self.assertRaises(ValidationError):
            fsvc.finalize_payment(p, self.membership_officer)     # no finalise permission
        p = fsvc.finalize_payment(p, self.accounts)
        self.assertEqual(p.status, Payment.COMPLETED)
        self.assertRegex(p.receipt_number, r"^RCP-\d{4}-\d{6}$")
        with self.assertRaises(ValidationError):
            fsvc.finalize_payment(p, self.accounts)               # cannot finalise twice

    def test_pending_payments_reserve_balance(self):
        self.pay(10000, finalize=False, user=self.membership_officer)
        with self.assertRaises(ValidationError):
            self.pay(5000, finalize=False, user=self.membership_officer)

    def test_reversal_restores_balance_and_is_immutable(self):
        p, _ = self.pay(12000)
        with self.assertRaises(ValidationError):
            fsvc.reverse_payment(p, self.accounts, "")
        adj = fsvc.reverse_payment(p, self.accounts, "Cheque bounced")
        p.refresh_from_db()
        self.assertEqual(p.status, Payment.REVERSED)
        self.assertEqual(self.fee_due.balance, Decimal("12000"))
        adj.reason = "edited"
        with self.assertRaises(PermissionError):
            adj.save()
        with self.assertRaises(PermissionError):
            adj.delete()
        with self.assertRaises(ValidationError):
            fsvc.reverse_payment(p, self.accounts, "again")

    def test_partial_and_full_refund(self):
        p, _ = self.pay(12000)
        fsvc.refund_payment(p, self.accounts, 2000, "Discount approved by committee")
        p.refresh_from_db()
        self.assertEqual(p.status, Payment.PARTIALLY_REFUNDED)
        self.assertEqual(self.fee_due.paid_amount, Decimal("10000"))
        with self.assertRaises(ValidationError):
            fsvc.refund_payment(p, self.accounts, 10001, "too much")
        fsvc.refund_payment(p, self.accounts, 10000, "Membership withdrawn")
        p.refresh_from_db()
        self.assertEqual(p.status, Payment.REFUNDED)
        self.assertEqual(p.adjustments.filter(adjustment_type=PaymentAdjustment.REFUND).count(), 2)

    def test_revenue_net_of_refunds(self):
        from django.utils import timezone
        p, _ = self.pay(12000)
        fsvc.refund_payment(p, self.accounts, 2000, "partial refund")
        today = timezone.localdate()
        rev = fsvc.revenue_between(today, today)
        self.assertEqual(rev, Decimal("10000"))

    def test_due_must_belong_to_member(self):
        other = self.make_member("Other Person", mobile="03004444444")
        with self.assertRaises(ValidationError):
            fsvc.record_payment(member=other, amount=100, category=self.fee_due.category, method=self.cash,
                                user=self.accounts, idempotency_key=key(), due=self.fee_due)

    def test_receipt_pdf_and_words(self):
        p, _ = self.pay(12000)
        pdf = render_receipt_pdf(p)
        self.assertTrue(pdf[:5] == b"%PDF-")
        self.assertIn("Twelve Thousand", amount_in_words(Decimal("12000")))


class PaymentViewTests(Fixtures, TestCase):
    def setUp(self):
        self.build_fixtures()
        self.client.login(username="accounts", password=PASSWORD)
        self.due = Due.objects.get(member=self.member, category__code="MEMBERSHIP")

    def test_double_submit_of_payment_form_creates_one_payment(self):
        data = {"member": self.member.member_id, "due": self.due.pk, "category": self.due.category.pk, "method": self.cash.pk,
                "amount": "3000", "payment_date": self.due.due_date.isoformat(), "finalize": "on", "idempotency_key": key()}
        r1 = self.client.post(reverse("finance:payment_create"), data)
        r2 = self.client.post(reverse("finance:payment_create"), data)
        self.assertEqual(r1.status_code, 302)
        self.assertEqual(r2.status_code, 302)
        self.assertEqual(Payment.objects.filter(member=self.member).count(), 1)
        p = Payment.objects.get(member=self.member)
        r = self.client.get(reverse("finance:receipt", args=[p.pk]))
        self.assertContains(r, p.receipt_number)
        r = self.client.get(reverse("finance:receipt", args=[p.pk]), {"format": "pdf"})
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF-"))
