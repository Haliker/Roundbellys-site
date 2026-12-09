"""Customer pay page for office pay links (/pay/<token>/) and Square's payment notifications (/square/webhook/)."""
import json
import logging

from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import square
from django import forms

from . import pricing, quotes
from .models import CateringQuote, PaymentRequest, SquareCheckout

log = logging.getLogger(__name__)


def _ctx(pr, **extra):
    fee = square.card_fee(pr.amount)
    extra.setdefault("co", pr.checkouts.filter(status=SquareCheckout.PAID).first())
    return {"pr": pr, "fee": fee, "card_total": pr.amount + fee, "pct": square.fee_pct().normalize(),
            "card_ok": square.enabled(), **extra}


def pay_page(request, token):
    pr = get_object_or_404(PaymentRequest, token=token)
    if request.method == "POST" and pr.status == PaymentRequest.OPEN and square.enabled():
        try:
            co = square.request_checkout(pr, lambda c: request.build_absolute_uri(
                reverse("web:pay_done", args=[pr.token, c.token])))
        except square.SquareError as e:
            log.warning("Square pay link failed for request %s: %s", pr.pk, e)
            return render(request, "web/pay.html", _ctx(pr, error=True))
        return redirect(co.url)
    return render(request, "web/pay.html", _ctx(pr))


def pay_done(request, token, co_token):
    pr = get_object_or_404(PaymentRequest, token=token)
    co = get_object_or_404(SquareCheckout, token=co_token, payment_request=pr)
    if co.status != SquareCheckout.PAID:
        try:
            square.confirm(co)
        except square.SquareError as e:
            log.warning("Square check failed for checkout %s: %s", co.pk, e)
    pr.refresh_from_db()
    co.refresh_from_db()
    return render(request, "web/pay.html", _ctx(pr, returned=True, co=co,
                                                 tries=int(request.GET.get("t", "0") or 0)))


@csrf_exempt
@require_POST
def webhook(request):
    if not square.valid_signature(request):
        return HttpResponseForbidden("bad signature")
    try:
        square.handle_event(json.loads(request.body or b"{}"))
    except square.SquareError as e:  # Square tries again when we don't answer 200
        log.warning("Square webhook processing failed: %s", e)
        return HttpResponse(status=503)
    except ValueError:
        pass
    return HttpResponse("ok")


class ApproveForm(forms.Form):
    typed_name = forms.CharField(label="Type your name to approve", max_length=100)
    agree = forms.BooleanField(label="I approve this quote and the terms above.")


def quote_page(request, token):
    q = get_object_or_404(CateringQuote.objects.select_related("deposit_request"), token=token)
    if q.status == CateringQuote.DRAFT:
        return render(request, "web/quote.html", {"q": q, "not_ready": True}, status=404)
    form = ApproveForm(request.POST or None, initial={"typed_name": q.name})
    if request.method == "POST" and quotes.can_approve(q) and form.is_valid():
        pr = quotes.approve(q, form.cleaned_data["typed_name"].strip())
        return redirect("web:pay", token=pr.token)
    if request.method == "POST" and q.status == CateringQuote.APPROVED and q.deposit_request_id:
        return redirect("web:pay", token=q.deposit_request.token)
    return render(request, "web/quote.html", {
        "q": q, "lines": q.lines.all(), "form": form, "can_approve": quotes.can_approve(q),
        "details": [d for d in q.details.all() if d.value.strip()],
        "card_pct": pricing.CARD_FEE_PCT, "extra_hour": pricing.EXTRA_HOUR})
