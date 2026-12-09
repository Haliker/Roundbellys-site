"""Catering quotes.

Office: Catering requests -> "Make a quote" (lines filled from pricing.py, editable) -> "Save and email the quote".
Customer: /quote/<token>/ -> types their name, ticks the terms -> "Approve and pay deposit" -> /pay/<token>/
(the deposit PaymentRequest, card +3% or check). Deposit paid (card here, or "Deposit paid by check" in the office)
-> the date is booked (private Booking) and the request marked Booked. The balance pay link is emailed by itself on
the balance due date (7 days before the event): `send_due_balances`, run at most once a day per worker by
`DailyKick` (any page visit), by `manage.py send_balance_links`, or by the office "Send balance link now".
"""
import logging
import threading
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from . import pricing
from .models import Booking, CateringQuote, CateringRequest, PaymentRequest, QuoteDetail, QuoteLine, SiteSettings

log = logging.getLogger(__name__)


# ---------------------------------------------------------------- building
def price_lines(style, guests, addons, extra_hours):
    """[(description, qty, unit_price)] from the price rules - the same numbers the website's estimator uses."""
    est = pricing.estimate(style, guests, addons, extra_hours)
    s = pricing.STYLES[style]
    out = [(f"{s['name']} pizza ({s['hours']}-hour service)", Decimal(est["guests"]), s["rate"])]
    for k in est["addons"]:
        out.append((pricing.ADDONS[k]["name"], Decimal(est["guests"]), pricing.ADDONS[k]["rate"]))
    if est["minimum_applies"]:
        out.append((f"Event minimum ({s['name']}, ${s['minimum']:,.0f})", Decimal(1), est["minimum"] - est["food"]))
    if est["extra_hours"]:
        out.append(("Extra service time (per hour)", Decimal(est["extra_hours"]), pricing.EXTRA_HOUR))
    return out


def rebuild_lines(q):
    q.lines.all().delete()
    for i, (d, qty, price) in enumerate(price_lines(q.style, q.guests, q.addons, q.extra_hours)):
        QuoteLine.objects.create(quote=q, description=d, qty=qty, unit_price=price, sort=i)
    q.recalc()


STANDARD_DETAILS = ["Napkin color", "Plate color", "Plasticware color"]
ADDON_DETAILS = {"donuts": ["Donut sprinkles / toppings"], "cheesecake": ["Cheesecake toppings"],
                 "salad": ["Salad dressings"], "breadsticks": ["Breadstick sauces"]}


def default_details(q):
    """Blank rows to fill in, matched to what they ordered. Only adds labels the quote doesn't have yet."""
    labels = []
    if q.style == "buffet":
        labels.append("Pizza choices (5)")
    labels += STANDARD_DETAILS
    for k in q.addons or []:
        labels += ADDON_DETAILS.get(k, [])
    labels.append("Day-of contact (name + phone)")
    have = {d.label.lower() for d in q.details.all()}
    start = q.details.count()
    for i, lab in enumerate(l for l in labels if l.lower() not in have):
        QuoteDetail.objects.create(quote=q, label=lab, sort=start + i)


def from_request(cr):
    site = SiteSettings.get()
    q = CateringQuote.objects.create(
        catering=cr, name=cr.name, email=cr.email, phone=cr.phone, event_type=cr.event_type,
        event_date=cr.event_date, start_time=cr.start_time, venue=cr.venue, address=cr.address,
        style=cr.style if cr.style in pricing.STYLES else "truck", guests=cr.guests, addons=cr.addons or [],
        extra_hours=cr.extra_hours, tax_pct=site.catering_tax_pct,
        valid_until=timezone.localdate() + timedelta(days=site.quote_valid_days))
    rebuild_lines(q)
    default_details(q)
    return q


# ---------------------------------------------------------------- sending + approving
def send(q, base):
    from . import emails
    e = emails.quote_sent(q, base)
    if e and e.status == "sent":
        q.status, q.sent_at = (CateringQuote.SENT if q.status == CateringQuote.DRAFT else q.status), timezone.now()
        q.save(update_fields=["status", "sent_at"])
        if q.catering_id:
            CateringRequest.objects.filter(pk=q.catering_id, status__in=[
                CateringRequest.NEW, CateringRequest.CONTACTED, CateringRequest.TASTING]).update(
                status=CateringRequest.QUOTED)
    return e


def can_approve(q):
    today = timezone.localdate()
    return q.status == CateringQuote.SENT and q.valid_until >= today and q.event_date > today


def approve(q, typed_name):
    """Customer approved: make (once) the deposit pay request. Returns it."""
    with transaction.atomic():
        q = CateringQuote.objects.select_for_update().get(pk=q.pk)
        if q.status == CateringQuote.APPROVED and q.deposit_request_id:
            return q.deposit_request
        q.status, q.approved_at, q.approved_name = CateringQuote.APPROVED, timezone.now(), typed_name[:100]
        q.deposit_request = PaymentRequest.objects.create(
            catering=q.catering, name=q.name, email=q.email, amount=q.deposit,
            description=f"Deposit for your {q.event_type.lower()} on {q.event_date:%B %-d, %Y} (quote {q.number})"[:200])
        q.save(update_fields=["status", "approved_at", "approved_name", "deposit_request"])
        pk = q.pk
        transaction.on_commit(lambda: _approved_alert(pk))
        return q.deposit_request


def _approved_alert(pk):
    from . import emails
    try:
        emails.quote_approved(CateringQuote.objects.get(pk=pk), emails.base_url())
    except Exception:  # noqa: BLE001
        log.exception("Quote approved alert failed for %s", pk)


def book_event(q):
    """Block the date on the calendar (private catering) once; mark the request Booked."""
    cr = q.catering
    if cr and cr.bookings.filter(cancelled=False).exists():
        pass
    elif not Booking.objects.filter(notes__contains=f"quote {q.number}", cancelled=False).exists():
        start = q.start_time
        end_h = min(23, start.hour + q.service_hours)
        Booking.objects.create(kind=Booking.PRIVATE, title=f"{q.name} - {q.event_type}", date=q.event_date,
                               start_time=start, end_time=start.replace(hour=end_h), venue=q.venue,
                               address=q.address or "-", from_request=cr,
                               notes=f"Booked when the deposit for quote {q.number} was paid.")
    if cr and cr.status != CateringRequest.BOOKED:
        cr.status = CateringRequest.BOOKED
        cr.save(update_fields=["status"])


def on_payment(pr):
    """Called (inside the payment's transaction) when any PaymentRequest is paid."""
    q = getattr(pr, "deposit_for", None)
    if q is not None:
        book_event(q)


def deposit_paid_by_check(q):
    pr = q.deposit_request
    if pr is None or pr.status == PaymentRequest.PAID:
        return False
    with transaction.atomic():
        pr.status, pr.paid_at, pr.paid_total = PaymentRequest.PAID, timezone.now(), pr.amount
        pr.save(update_fields=["status", "paid_at", "paid_total"])
        book_event(q)
    return True


# ---------------------------------------------------------------- balance
def send_balance(q, base):
    """Make (once) and email the balance pay link. Returns the PaymentRequest, or None if not ready."""
    from . import emails
    with transaction.atomic():
        q = CateringQuote.objects.select_for_update().select_related("deposit_request").get(pk=q.pk)
        if q.status != CateringQuote.APPROVED or not q.deposit_paid:
            return None
        if q.balance_request_id:
            pr = q.balance_request
        else:
            amount = q.total - q.deposit_request.amount
            if amount <= 0:
                return None
            pr = PaymentRequest.objects.create(
                catering=q.catering, name=q.name, email=q.email, amount=amount,
                description=f"Balance for your {q.event_type.lower()} on {q.event_date:%B %-d, %Y} (quote {q.number})"[:200])
            q.balance_request = pr
            q.save(update_fields=["balance_request"])
    if pr.status == PaymentRequest.OPEN and not pr.emailed_at:
        emails.payment_request(pr, base)
    return pr


def send_due_balances(base=None):
    from . import emails
    base = base or emails.base_url()
    today = timezone.localdate()
    due = CateringQuote.objects.filter(status=CateringQuote.APPROVED, balance_request__isnull=True,
                                       deposit_request__status=PaymentRequest.PAID, event_date__gte=today,
                                       event_date__lte=today + timedelta(days=pricing.BALANCE_DAYS))
    sent = 0
    for q in due:
        try:
            if send_balance(q, base):
                sent += 1
        except Exception:  # noqa: BLE001
            log.exception("Balance link failed for quote %s", q.pk)
    return sent


class DailyKick:
    """Middleware: the first page visit of the day (per worker) sends any balance links that are due, in the
    background. Safe to run more than once - each quote gets one balance link."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.conf import settings
        if not getattr(settings, "DAILY_KICK", True):
            return self.get_response(request)
        key = f"daily-kick:{timezone.localdate():%Y-%m-%d}"
        if cache.add(key, True, 60 * 60 * 26):
            threading.Thread(target=self._run, daemon=True).start()
        return self.get_response(request)

    @staticmethod
    def _run():
        try:
            send_due_balances()
        except Exception:  # noqa: BLE001
            log.exception("Daily balance run failed")
