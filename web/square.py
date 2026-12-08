"""Card payments through Roundbelly's own Square account.

Nobody types a card number on our site: we make a Square payment page (a "payment link") for an exact amount we
worked out ourselves, send the buyer there, and Square sends them back. A payment only counts once we have asked
Square directly for it (by its id) and it says COMPLETED, for this checkout's Square order, for at least the amount
we asked for - so a faked notification or a fiddled-with link can never mark anything paid.

Two kinds of checkout:
- fundraiser: a buyer's pizza order. It waits on the SquareCheckout row and becomes a real Order only when paid
  (unpaid card orders never reach the seller, the coordinator or the packing sheet). Buyers pay the menu price;
  the group absorbs the 3% in settlement (card sales are credited at 97%).
- request: an office pay link (catering deposit...). Card payments add SQUARE_CARD_FEE_PCT (3%) as its own line.

Square tells us about payments at /square/webhook/ (signed with SQUARE_WEBHOOK_SIGNATURE_KEY); the buyer coming
back to our "done" page checks too, so either one alone is enough.
"""
import base64
import hashlib
import hmac
import json
import logging
import urllib.error
import urllib.request
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import Order, OrderLine, PaymentRequest, SquareCheckout, WholesaleOrder, WholesaleOrderLine

log = logging.getLogger(__name__)
CENT = Decimal("0.01")


class SquareError(Exception):
    pass


def enabled():
    return bool(settings.SQUARE_ACCESS_TOKEN and settings.SQUARE_LOCATION_ID)


def _base():
    return ("https://connect.squareupsandbox.com" if settings.SQUARE_ENVIRONMENT == "sandbox"
            else "https://connect.squareup.com")


def api(method, path, body=None):
    if not enabled():
        raise SquareError("Square isn't set up.")
    req = urllib.request.Request(
        _base() + path, method=method, data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {settings.SQUARE_ACCESS_TOKEN}", "Square-Version": settings.SQUARE_VERSION,
                 "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode()
    except urllib.error.HTTPError as exc:
        try:
            errs = json.loads(exc.read().decode()).get("errors") or []
            detail = "; ".join(e.get("detail") or e.get("code", "") for e in errs)
        except Exception:  # noqa: BLE001
            detail = ""
        raise SquareError(f"Square said {exc.code}{': ' + detail if detail else ''}")
    except OSError as exc:
        raise SquareError(f"Couldn't reach Square: {exc}")
    return json.loads(raw) if raw else {}


def cents(amount):
    return int((Decimal(amount) * 100).quantize(Decimal("1")))


def dollars(money):
    return (Decimal((money or {}).get("amount") or 0) / 100).quantize(CENT)


def fee_pct():
    try:
        return Decimal(str(settings.SQUARE_CARD_FEE_PCT or 0))
    except Exception:  # noqa: BLE001
        return Decimal("0")


def card_fee(amount):
    return (Decimal(amount) * fee_pct() / 100).quantize(CENT)


def _line(name, qty, price, note=""):
    item = {"name": name[:255], "quantity": str(qty), "base_price_money": {"amount": cents(price), "currency": "USD"}}
    if note:
        item["note"] = note[:500]
    return item


def _make_link(co, line_items, reference, return_url, email="", phone=""):
    checkout = {"redirect_url": return_url, "allow_tipping": False, "ask_for_shipping_address": False}
    if "@" in (settings.OFFICE_EMAIL or ""):
        checkout["merchant_support_email"] = settings.OFFICE_EMAIL
    body = {"idempotency_key": str(uuid.uuid4()),
            "order": {"location_id": settings.SQUARE_LOCATION_ID, "reference_id": reference[:40],
                      "line_items": line_items},
            "checkout_options": checkout}
    pre = {}
    if email:
        pre["buyer_email"] = email
    digits = "".join(ch for ch in phone or "" if ch.isdigit())
    if len(digits) == 10:
        pre["buyer_phone_number"] = "+1" + digits
    if pre:
        body["pre_populated_data"] = pre
    link = api("POST", "/v2/online-checkout/payment-links", body).get("payment_link") or {}
    if not link.get("url") or not link.get("order_id"):
        raise SquareError("Square didn't return a payment page.")
    co.link_id, co.square_order_id, co.url = link.get("id", ""), link["order_id"], link["url"]
    co.save(update_fields=["link_id", "square_order_id", "url"])
    return co


# ---------------------------------------------------------------- making checkouts
def fundraiser_checkout(seller, buyer, lines, return_url_for):
    """buyer = cleaned BuyerForm data; lines = [(flavor, size, qty, price)] priced on the server.
    return_url_for(checkout) -> absolute URL Square sends the buyer back to."""
    from .content import FLAVORS, SIZES
    names, sizes = {f["slug"]: f["name"] for f in FLAVORS}, dict(SIZES)
    f = seller.fundraiser
    total = sum((Decimal(p) * q for _, _, q, p in lines), Decimal("0"))
    co = SquareCheckout.objects.create(
        kind=SquareCheckout.FUNDRAISER, seller=seller, amount=total, buyer_name=buyer["buyer_name"].strip(),
        buyer_phone=buyer.get("buyer_phone", ""), buyer_email=buyer.get("buyer_email", ""),
        note=buyer.get("note", ""), lines=[[s, z, q, str(p)] for s, z, q, p in lines])
    items = [_line(f'{names.get(s, s)} {sizes.get(z, z)} pizza', q, p, f"{f.group} fundraiser - seller {seller.display}")
             for s, z, q, p in lines]
    return _make_link(co, items, f"FR-{f.pk}-{seller.code}", return_url_for(co), co.buyer_email, co.buyer_phone)


def wholesale_checkout(customer, lines, delivery_date, note, return_url_for):
    """A store paying for its order by card (no card fee). The order is made only once Square says it's paid."""
    from .content import FLAVORS, SIZES
    names, sizes = {f["slug"]: f["name"] for f in FLAVORS}, dict(SIZES)
    total = sum((Decimal(p) * q for _, _, q, p in lines), Decimal("0"))
    co = SquareCheckout.objects.create(
        kind=SquareCheckout.WHOLESALE, wholesale_customer=customer, amount=total, buyer_name=customer.business,
        buyer_phone=customer.phone, buyer_email=customer.email, note=note[:200], delivery_date=delivery_date,
        lines=[[s, z, q, str(p)] for s, z, q, p in lines])
    items = [_line(f'{names.get(s, s)} {sizes.get(z, z)} pizza (wholesale)', q, p) for s, z, q, p in lines]
    return _make_link(co, items, f"WS-{customer.pk}", return_url_for(co), customer.email, customer.phone)


def make_wholesale_order(customer, lines, payment, delivery_date, note, paid=False):
    """The one place a wholesale order is written (pay-on-delivery now, card once paid)."""
    order = WholesaleOrder.objects.create(customer=customer, payment=payment, paid=paid,
                                          delivery_date=delivery_date, note=(note or "")[:300])
    for s, z, q, p in lines:
        WholesaleOrderLine.objects.create(order=order, flavor=s, size=z, qty=int(q), unit_price=Decimal(p))
    order.pizzas = sum(int(q) for _, _, q, _ in lines)
    order.total = sum((Decimal(p) * int(q) for _, _, q, p in lines), Decimal("0"))
    order.save(update_fields=["pizzas", "total"])
    return order


def request_checkout(pr, return_url_for):
    fee = card_fee(pr.amount)
    co = SquareCheckout.objects.create(kind=SquareCheckout.REQUEST, payment_request=pr, amount=pr.amount, fee=fee)
    items = [_line(pr.description, 1, pr.amount, "Roundbelly's Pizza")]
    if fee > 0:
        items.append(_line(f"Credit card processing fee ({fee_pct().normalize():f}%)", 1, fee,
                           "Pay by check to avoid this fee."))
    return _make_link(co, items, f"PR-{pr.pk}", return_url_for(co), pr.email)


# ---------------------------------------------------------------- recording payments
def _payment_ids(co):
    order = api("GET", f"/v2/orders/{co.square_order_id}").get("order") or {}
    return [t.get("payment_id") or t.get("id") for t in order.get("tenders") or [] if t.get("payment_id") or t.get("id")]


def confirm(co, payment_id=None):
    """Ask Square whether this checkout has been paid; record it once. Returns True when it is paid."""
    if co.status == SquareCheckout.PAID:
        return True
    if not co.square_order_id:
        return False
    ids = [payment_id] if payment_id else _payment_ids(co)
    for pid in ids:
        pay = api("GET", f"/v2/payments/{pid}").get("payment") or {}
        if pay.get("status") != "COMPLETED" or pay.get("order_id") != co.square_order_id:
            continue
        if pay.get("location_id") and pay["location_id"] != settings.SQUARE_LOCATION_ID:
            continue
        paid = dollars(pay.get("total_money") or pay.get("amount_money"))
        if paid < co.amount + co.fee:
            log.warning("Square payment %s for checkout %s is short: %s < %s", pid, co.pk, paid, co.amount + co.fee)
            continue
        card = (pay.get("card_details") or {}).get("card") or {}
        label = ""
        if card:
            label = f"{(card.get('card_brand') or 'Card').replace('_', ' ').title()} ending {card.get('last_4', '????')}"
        elif pay.get("source_type"):
            label = pay["source_type"].replace("_", " ").title()
        if _record(co, pid, paid, label, pay.get("receipt_url", "")):
            return True
    return co.status == SquareCheckout.PAID


def _record(co, pid, paid, label, receipt):
    """Turn a confirmed payment into what it pays for. Safe to call twice (webhook + buyer coming back)."""
    with transaction.atomic():
        locked = SquareCheckout.objects.select_for_update().get(pk=co.pk)
        if locked.status == SquareCheckout.PAID:
            co.refresh_from_db()
            return True
        locked.status, locked.payment_id, locked.paid_total = SquareCheckout.PAID, pid, paid
        locked.card, locked.receipt_url, locked.paid_at = label[:60], (receipt or "")[:500], timezone.now()
        if locked.kind == SquareCheckout.FUNDRAISER:
            seller = locked.seller
            f = seller.fundraiser
            note = locked.note
            if not f.taking_orders:
                note = (note + " " if note else "") + "(paid after the sale closed)"
            order = Order.objects.create(
                fundraiser=f, seller=seller, how=Order.ONLINE, buyer_name=locked.buyer_name,
                buyer_phone=locked.buyer_phone, buyer_email=locked.buyer_email, payment=Order.CARD, collected=True,
                note=note[:200])
            for s, z, q, p in locked.lines:
                OrderLine.objects.create(order=order, flavor=s, size=z, qty=int(q), unit_price=Decimal(p))
            order.pizzas = sum(int(q) for _, _, q, _ in locked.lines)
            order.total = sum((Decimal(p) * int(q) for _, _, q, p in locked.lines), Decimal("0"))
            order.save(update_fields=["pizzas", "total"])
            locked.order = order
        elif locked.kind == SquareCheckout.WHOLESALE:
            locked.wholesale_order = make_wholesale_order(
                locked.wholesale_customer, locked.lines, WholesaleOrder.CARD, locked.delivery_date, locked.note,
                paid=True)
        else:
            pr = PaymentRequest.objects.select_for_update().get(pk=locked.payment_request_id)
            pr.status, pr.paid_at, pr.paid_total = PaymentRequest.PAID, timezone.now(), paid
            pr.save(update_fields=["status", "paid_at", "paid_total"])
            from . import quotes
            quotes.on_payment(pr)
            if pr.catering_id:
                from .models import CateringRequest
                cr = CateringRequest.objects.select_for_update().get(pk=pr.catering_id)
                stamp = f"{timezone.localdate():%b %-d, %Y}: {pr.description} paid online, ${paid:,.2f} ({label or 'card'})."
                cr.office_notes = (cr.office_notes + "\n" if cr.office_notes else "") + stamp
                cr.save(update_fields=["office_notes"])
        locked.save()
        transaction.on_commit(lambda: _after_paid(locked.pk))
    co.refresh_from_db()
    return True


def _after_paid(pk):
    from . import emails
    co = SquareCheckout.objects.select_related("order", "payment_request", "seller__fundraiser").get(pk=pk)
    base = emails.base_url()
    try:
        if co.kind == SquareCheckout.FUNDRAISER and co.order_id:
            emails.order_emails(co.order, base)
        elif co.kind == SquareCheckout.WHOLESALE and co.wholesale_order_id:
            emails.wholesale_order(co.wholesale_order, base)
        elif co.payment_request_id:
            emails.payment_received(co, base)
    except Exception:  # noqa: BLE001 - the payment is recorded either way
        log.exception("After-payment emails failed for checkout %s", pk)


# ---------------------------------------------------------------- webhook
def valid_signature(request):
    key = settings.SQUARE_WEBHOOK_SIGNATURE_KEY
    given = request.headers.get("x-square-hmacsha256-signature", "")
    if not key or not given:
        return False
    url = settings.SQUARE_WEBHOOK_URL or request.build_absolute_uri()
    digest = hmac.new(key.encode(), (url + request.body.decode("utf-8")).encode(), hashlib.sha256).digest()
    return hmac.compare_digest(base64.b64encode(digest).decode(), given)


def handle_event(event):
    obj = (event.get("data") or {}).get("object") or {}
    payment = obj.get("payment") or {}
    order_id = payment.get("order_id")
    if not order_id:
        return
    co = SquareCheckout.objects.filter(square_order_id=order_id).first()
    if co:
        confirm(co, payment.get("id") or None)
