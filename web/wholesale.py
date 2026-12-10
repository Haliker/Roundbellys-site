"""Wholesale ordering for stores: /wholesale/login/, /wholesale/order/, /wholesale/orders/.

Stores are plain (non-office) Django users linked to a WholesaleCustomer; the office invites them, they set their
own password from the emailed link. Prices come from the store's own price list (else standard wholesale prices),
always worked out on the server. Minimum order: content.WHOLESALE_MIN pizzas. Pay by card (Square, no fee - the
order only exists once paid) or pay on delivery.
"""
import logging
from datetime import timedelta
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.tokens import default_token_generator
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import content, emails, square, store_signs
from .models import SquareCheckout, WholesaleCustomer, WholesaleOrder

log = logging.getLogger(__name__)
MAX_EACH = 500


def customer_of(user):
    if not user.is_authenticated:
        return None
    c = getattr(user, "wholesale", None)
    return c if c and c.active else None


def store_required(view):
    @wraps(view)
    def inner(request, *args, **kwargs):
        c = customer_of(request.user)
        if c is None:
            return redirect(f"{reverse('web:ws_login')}?next={request.path}")
        request.store = c
        return view(request, *args, **kwargs)
    return inner


# ---------------------------------------------------------------- logging in
class StoreLoginForm(AuthenticationForm):
    username = forms.EmailField(label="Email", widget=forms.EmailInput(attrs={"autocomplete": "email", "autofocus": True}))

    def clean_username(self):
        return self.cleaned_data["username"].strip().lower()

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if customer_of(user) is None:
            raise forms.ValidationError("This login isn't set up for wholesale ordering. Call us and we'll sort it out.",
                                        code="not_store")


class StoreLogin(auth_views.LoginView):
    template_name = "web/ws/login.html"
    authentication_form = StoreLoginForm
    redirect_authenticated_user = False

    def get_success_url(self):
        url = self.get_redirect_url()
        return url if url.startswith("/wholesale/") else reverse("web:ws_order")


@require_POST
def logout_view(request):
    from django.contrib.auth import logout
    logout(request)
    messages.success(request, "You're logged out.")
    return redirect("web:ws_login")


class SetPassword(auth_views.PasswordResetConfirmView):
    """The invite and 'forgot password' links both land here."""
    template_name = "web/ws/set_password.html"
    success_url = reverse_lazy("web:ws_login")
    post_reset_login = False

    def form_valid(self, form):
        messages.success(self.request, "Password saved. Log in with your email and new password.")
        return super().form_valid(form)


class ForgotForm(forms.Form):
    email = forms.EmailField(label="Your login email")


def forgot(request):
    form = ForgotForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        c = WholesaleCustomer.objects.filter(email__iexact=form.cleaned_data["email"].strip(), active=True,
                                             user__isnull=False).first()
        if c:
            emails.wholesale_login_link(c, emails.base_url(request), reset=True)
        messages.success(request, "If that email has a wholesale login, we just sent it a link to set a new password.")
        return redirect("web:ws_login")
    return render(request, "web/ws/forgot.html", {"form": form})


# ---------------------------------------------------------------- ordering
class StoreOrderForm(forms.Form):
    delivery_date = forms.DateField(required=False, label="Delivery date you'd like",
                                    widget=forms.DateInput(attrs={"type": "date"}))
    note = forms.CharField(required=False, max_length=300, label="Anything we should know?",
                           widget=forms.Textarea(attrs={"rows": 2}))
    payment = forms.ChoiceField(widget=forms.RadioSelect, label="How would you like to pay?")

    def __init__(self, *args, choices=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["payment"].choices = choices
        if len(choices) == 1:
            self.fields["payment"].initial = choices[0][0]

    def clean_delivery_date(self):
        d = self.cleaned_data.get("delivery_date")
        if d and d <= timezone.localdate():
            raise forms.ValidationError("Pick a day after today.")
        return d


def _abs(request, name, *args):
    return request.build_absolute_uri(reverse(name, args=args))


@store_required
def order(request):
    c = request.store
    own = c.own_prices()
    price_fn = lambda slug, size: content.wholesale_price(slug, size, own)  # noqa: E731
    choices = []
    if square.enabled():
        choices.append((WholesaleOrder.CARD, "Pay by card now"))
    choices.append((WholesaleOrder.DELIVERY, "Pay on delivery"))
    form = StoreOrderForm(request.POST or None, choices=choices)
    posted, grid_error, card_error = request.POST, None, None
    if request.method == "GET" and request.GET.get("reorder"):
        last = WholesaleOrder.objects.filter(customer=c, pk=request.GET["reorder"]).first()
        if last:
            posted = {f"q_{l.flavor}_{l.size}": str(l.qty) for l in last.lines.all()}
    if request.method == "POST":
        lines = content.read_grid(request.POST, max_each=MAX_EACH, price_fn=price_fn)
        count = sum(q for _, _, q, _ in lines)
        if not lines:
            grid_error = "Pick at least one pizza."
        elif count < content.WHOLESALE_MIN:
            grid_error = (f"The minimum order is {content.WHOLESALE_MIN} pizzas. You have {count} - "
                          f"add {content.WHOLESALE_MIN - count} more.")
        if form.is_valid() and not grid_error:
            d = form.cleaned_data
            if d["payment"] == WholesaleOrder.CARD and square.enabled():
                try:
                    co = square.wholesale_checkout(c, lines, d["delivery_date"], d["note"],
                                                   lambda co: _abs(request, "web:ws_paid", co.token))
                except square.SquareError as e:
                    log.warning("Square wholesale checkout failed for %s: %s", c.pk, e)
                    card_error = "Card payment isn't working right now. Try again in a few minutes, or choose pay on delivery."
                else:
                    return redirect(co.url)
            else:
                o = square.make_wholesale_order(c, lines, WholesaleOrder.DELIVERY, d["delivery_date"], d["note"])
                emails.wholesale_order(o, emails.base_url(request))
                messages.success(request, f"Thanks! Order {o.number} is in. We'll confirm your delivery day.")
                return redirect("web:ws_order_detail", pk=o.pk)
    return render(request, "web/ws/order.html", {
        "store": c, "form": form, "grid": content.order_grid(price_fn), "posted": posted, "grid_error": grid_error,
        "card_error": card_error, "card_ok": square.enabled(), "minimum": content.WHOLESALE_MIN, "max_each": MAX_EACH,
        "last": c.orders.exclude(status=WholesaleOrder.CANCELLED).first(),
        "tomorrow": (timezone.localdate() + timedelta(days=1)).isoformat()})


@store_required
def paid(request, token):
    co = get_object_or_404(SquareCheckout, token=token, wholesale_customer=request.store)
    if co.status != SquareCheckout.PAID:
        try:
            square.confirm(co)
        except square.SquareError as e:
            log.warning("Square check failed for checkout %s: %s", co.pk, e)
        co.refresh_from_db()
    if co.wholesale_order_id:
        messages.success(request, f"Thanks! Order {co.wholesale_order.number} is paid and in. We'll confirm your delivery day.")
        return redirect("web:ws_order_detail", pk=co.wholesale_order_id)
    return render(request, "web/ws/wait.html", {"store": request.store, "tries": int(request.GET.get("t", "0") or 0)})


@store_required
def orders(request):
    return render(request, "web/ws/orders.html", {"store": request.store,
                                                  "orders": request.store.orders.all()[:100]})


@store_required
def order_detail(request, pk):
    o = get_object_or_404(WholesaleOrder, pk=pk, customer=request.store)
    return render(request, "web/ws/order_detail.html", {"store": request.store, "o": o, "lines": o.lines.all()})


# ---------------------------------------------------------------- in-store signs
FLAVOR_CHOICES = [(f["slug"], f["name"]) for f in content.FLAVORS]
SIZE_CHOICES = [("10", '10"'), ("12", '12"'), ("gf", 'Gluten-free 12"')]


class CarriesForm(forms.Form):
    carries_flavors = forms.MultipleChoiceField(label="Flavors you carry", choices=FLAVOR_CHOICES,
                                                widget=forms.CheckboxSelectMultiple)
    carries_sizes = forms.MultipleChoiceField(label="Sizes you carry", choices=SIZE_CHOICES,
                                              widget=forms.CheckboxSelectMultiple)


def sign_response(kind, store, download=False):
    if kind not in store_signs.KINDS:
        raise Http404
    data, ctype, fname = store_signs.make(kind, store)
    r = HttpResponse(data, content_type=ctype)
    r["Content-Disposition"] = f'{"attachment" if download else "inline"}; filename="{fname}"'
    r["Cache-Control"] = "no-store"
    return r


@store_required
def signs(request):
    c = request.store
    flavors, sizes = store_signs.carried(c)
    form = CarriesForm(request.POST or None, initial={"carries_flavors": [f["slug"] for f in flavors],
                                                      "carries_sizes": sizes})
    if request.method == "POST" and form.is_valid():
        c.carries_flavors = form.cleaned_data["carries_flavors"]
        c.carries_sizes = form.cleaned_data["carries_sizes"]
        c.save(update_fields=["carries_flavors", "carries_sizes"])
        messages.success(request, "Saved. Your signs now show just those pizzas.")
        return redirect("web:ws_signs")
    kinds = [{"kind": k, "title": t, "about": a} for k, (t, a, _) in store_signs.KINDS.items()]
    return render(request, "web/ws/signs.html", {"store": c, "form": form, "kinds": kinds})


@store_required
def sign_file(request, kind):
    return sign_response(kind, request.store, download=request.GET.get("download") == "1")


def token_link(customer, base):
    """Absolute set-password link for this store's login (valid until used or the password changes)."""
    from django.utils.encoding import force_bytes
    from django.utils.http import urlsafe_base64_encode
    u = customer.user
    return base + reverse("web:ws_set_password", args=[urlsafe_base64_encode(force_bytes(u.pk)),
                                                       default_token_generator.make_token(u)])


def ensure_user(customer):
    """Make (or update) the store's login: username = its email, no password until they set one, never office."""
    from django.contrib.auth.models import User
    email = customer.email.strip().lower()
    u = customer.user
    if u is None:
        u = User.objects.filter(username=email).first()
        if u and (u.is_staff or u.is_superuser or hasattr(u, "wholesale")):
            raise ValueError(f"{email} is already used by another login.")
        if u is None:
            u = User(username=email, email=email)
            u.set_unusable_password()
            u.save()
        customer.user = u
        customer.save(update_fields=["user"])
    elif u.username != email:
        if User.objects.filter(username=email).exclude(pk=u.pk).exists():
            raise ValueError(f"{email} is already used by another login.")
        u.username = u.email = email
        u.save(update_fields=["username", "email"])
    if u.is_active != customer.active:
        u.is_active = customer.active
        u.save(update_fields=["is_active"])
    return u
