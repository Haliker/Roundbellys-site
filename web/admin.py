from datetime import timedelta

from django import forms
from django.utils.safestring import mark_safe
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from . import pictures
from .models import (Booking, CateringRequest, ContactMessage, Fundraiser, FundraiserInquiry, Order, OrderLine, Seller,
                     SiteSettings, Testimonial, EmailLog, PaymentRequest, SquareCheckout, Picture, WholesaleCustomer, WholesaleOrder,
                     WholesaleOrderLine, WholesalePrice, CateringQuote, QuoteDetail, QuoteLine)


class UpcomingFilter(admin.SimpleListFilter):
    title = "when"
    parameter_name = "when"

    def lookups(self, request, model_admin):
        return [("upcoming", "Upcoming"), ("past", "Past")]

    def queryset(self, request, qs):
        today = timezone.localdate()
        if self.value() == "upcoming":
            return qs.filter(date__gte=today)
        if self.value() == "past":
            return qs.filter(date__lt=today).order_by("-date")
        return qs


class PictureForm(forms.ModelForm):
    """Adds a picture upload + remove box to an office form. Subclasses set PICTURE_FIELD / PICTURE_KIND."""
    PICTURE_FIELD, PICTURE_KIND, LABEL = "photo", "photo", "Photo"
    upload = forms.ImageField(required=False, label="Upload a picture",
                              help_text="JPG or PNG. Big phone photos are fine - we shrink them.")
    remove_picture = forms.BooleanField(required=False, label="Remove the current picture")

    def clean_upload(self):
        up = self.cleaned_data.get("upload")
        if up:
            try:
                self._picture = pictures.process(up, self.PICTURE_KIND)
            except pictures.PictureError as e:
                raise forms.ValidationError(str(e))
        return up

    def save(self, commit=True):
        obj = super().save(commit=False)
        old = getattr(obj, f"{self.PICTURE_FIELD}_id")
        if getattr(self, "_picture", None):
            setattr(obj, self.PICTURE_FIELD, Picture.objects.create(**self._picture))
        elif self.cleaned_data.get("remove_picture"):
            setattr(obj, self.PICTURE_FIELD, None)
        if commit:
            obj.save()
            self.save_m2m()
        new = getattr(obj, f"{self.PICTURE_FIELD}_id")
        if old and old != new:
            Picture.objects.filter(pk=old).delete()
        return obj


class BookingForm(PictureForm):
    PICTURE_FIELD, PICTURE_KIND = "photo", "photo"

    class Meta:
        model = Booking
        fields = "__all__"


def _preview(pic, height=140):
    if not pic:
        return "No picture yet."
    return format_html('<img src="{}" alt="" style="max-height:{}px;max-width:100%;border:1px solid #ccc;'
                       'background:#eee">', pic.url, height)


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    form = BookingForm
    list_display = ["date", "start_time", "end_time", "title", "kind", "address", "cancelled"]
    list_filter = [UpcomingFilter, "kind", "cancelled"]
    search_fields = ["title", "venue", "address", "notes"]
    date_hierarchy = "date"
    fieldsets = [
        (None, {"fields": ["kind", "title", "date", ("start_time", "end_time"), "venue", "address"]}),
        ("Shown on the website (public events only)", {"fields": ["description", "link", "current_photo", "upload",
                                                                   "remove_picture"]}),
        ("Office only", {"fields": ["cancelled", "from_request", "notes"]}),
    ]
    raw_id_fields = ["from_request"]
    readonly_fields = ["current_photo"]

    @admin.display(description="photo on the website")
    def current_photo(self, obj):
        return _preview(obj.photo if obj and obj.pk else None)

    def get_changeform_initial_data(self, request):
        data = super().get_changeform_initial_data(request)
        data.setdefault("kind", request.GET.get("kind", Booking.PUBLIC))
        return data


@admin.action(description="Book these dates on the calendar (private catering)")
def book_dates(modeladmin, request, queryset):
    made = 0
    for r in queryset:
        if r.bookings.exists():
            continue
        start = r.start_time
        hours = 2 if r.style == "truck" else 3
        end_h = min(23, start.hour + hours + (r.extra_hours or 0))
        Booking.objects.create(kind=Booking.PRIVATE, title=f"{r.name} - {r.event_type}", date=r.event_date,
                               start_time=start, end_time=start.replace(hour=end_h), venue=r.venue,
                               address=r.address, from_request=r)
        r.status = CateringRequest.BOOKED
        r.save(update_fields=["status"])
        made += 1
    messages.success(request, f"{made} date(s) booked. They now show as taken on the quote form.")


@admin.action(description="Make a quote")
def make_quote(modeladmin, request, queryset):
    from . import quotes
    made = [quotes.from_request(r) for r in queryset]
    if len(made) == 1:
        messages.info(request, "Here's the quote, filled in from their request and your price rules. Change anything, "
                               "then click \"Save and email the quote\".")
        return redirect("admin:web_cateringquote_change", made[0].pk)
    messages.success(request, f"{len(made)} quotes made. Open each one under Catering quotes to check and email it.")


@admin.action(description="Make a deposit pay link (25%% of the estimate)")
def make_deposit_link(modeladmin, request, queryset):
    made = None
    for r in queryset:
        made = PaymentRequest.objects.create(
            catering=r, name=r.name, email=r.email, amount=r.est_deposit,
            description=f"Deposit for your {r.event_type.lower()} on {r.event_date:%B %-d, %Y}"[:200])
    if made and queryset.count() == 1:
        messages.info(request, "Check the amount and wording, then click \"Save and email the pay link\".")
        return redirect("admin:web_paymentrequest_change", made.pk)
    messages.success(request, "Pay links made. Open each one under Payment requests to check it and email it.")


class PaymentRequestInline(admin.TabularInline):
    model = PaymentRequest
    extra = 0
    fields = ["description", "amount", "status", "emailed_at", "paid_at", "open_link"]
    readonly_fields = fields
    can_delete = False
    show_change_link = True

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="")
    def open_link(self, obj):
        return format_html('<a href="{}">Open</a>', reverse("admin:web_paymentrequest_change", args=[obj.pk]))


@admin.register(CateringRequest)
class CateringRequestAdmin(admin.ModelAdmin):
    inlines = [PaymentRequestInline]
    list_display = ["created", "name", "event_type", "event_date", "guests", "style_label", "est_total", "status",
                    "wants_tasting", "date_was_booked"]
    list_editable = ["status"]
    list_filter = ["status", "style", "wants_tasting", "event_type"]
    search_fields = ["name", "email", "phone", "address", "venue", "message"]
    date_hierarchy = "event_date"
    actions = [make_quote, book_dates, make_deposit_link]
    readonly_fields = ["created", "est_total", "est_deposit", "minimum_applied", "date_was_booked", "addon_list", "synced_at"]
    fieldsets = [
        ("Status", {"fields": ["status", "office_notes"]}),
        ("Contact", {"fields": ["name", "phone", "email"]}),
        ("Event", {"fields": ["event_type", "event_date", "start_time", "venue", "address", "date_was_booked"]}),
        ("What they picked", {"fields": ["style", "guests", "addon_list", "extra_hours", "est_total", "est_deposit",
                                         "minimum_applied"]}),
        ("Their answers", {"fields": ["had_pizza", "venue_ok", "wants_tasting", "tasting_when", "message"]}),
        ("Record", {"fields": ["created", "synced_at"]}),
    ]

    @admin.display(description="style")
    def style_label(self, obj):
        return obj.style_name

    @admin.display(description="add-ons")
    def addon_list(self, obj):
        return ", ".join(obj.addon_names) or "None"


@admin.action(description="Set up a fundraiser from this application")
def make_fundraiser(modeladmin, request, queryset):
    made = []
    for q in queryset:
        if Fundraiser.objects.filter(inquiry=q).exists():
            continue
        start = q.start_date or timezone.localdate() + timedelta(days=7)
        f = Fundraiser.objects.create(
            inquiry=q, group=q.group, organization=q.organization, coordinator=q.name, coordinator_email=q.email,
            coordinator_phone=q.phone, sale_start=start, sale_end=start + timedelta(days=13),
            delivery_address=q.delivery_address, color1=q.color1 or "#14284b", color2=q.color2 or "#f2a900")
        q.status = FundraiserInquiry.APPROVED
        q.save(update_fields=["status"])
        made.append(f)
    if made:
        messages.success(request, f"Set up {len(made)} fundraiser(s). Open each one to check the dates, then tick it on the "
                                  "Fundraisers list and choose \"Email the coordinator their dashboard link\".")


@admin.register(FundraiserInquiry)
class FundraiserInquiryAdmin(admin.ModelAdmin):
    actions = [make_fundraiser]
    list_display = ["created", "group", "organization", "name", "phone", "sellers", "start_date", "status"]
    list_editable = ["status"]
    list_filter = ["status"]
    search_fields = ["group", "organization", "name", "email", "phone"]


@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ["created", "topic", "name", "email", "phone", "business", "handled"]
    list_editable = ["handled"]
    list_filter = ["topic", "handled"]
    search_fields = ["name", "email", "business", "message"]


class SiteSettingsForm(PictureForm):
    PICTURE_FIELD, PICTURE_KIND = "share_image", "share"

    class Meta:
        model = SiteSettings
        exclude = ["share_image"]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["upload"].label = "New link-preview picture"
        self.fields["upload"].help_text = ("Shows when someone shares a link to the website. A wide picture works best; "
                                           "we trim it to 1200 x 630 from the middle.")


@admin.register(SiteSettings)
class SiteSettingsAdmin(admin.ModelAdmin):
    form = SiteSettingsForm
    readonly_fields = ["current_share_image"]

    @admin.display(description="Link-preview picture now")
    def current_share_image(self, obj):
        from django.templatetags.static import static
        if obj and obj.share_image:
            return _preview(obj.share_image, 160)
        return format_html('<img src="{}" alt="" style="max-height:160px;border:1px solid #ccc"> '
                           '<p>The standard Pizza Bus picture.</p>', static("web/img/share.jpg"))

    def has_add_permission(self, request):
        return not SiteSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Testimonial)
class TestimonialAdmin(admin.ModelAdmin):
    list_display = ["name", "organization", "page", "show", "quote"]
    list_editable = ["show"]
    list_filter = ["page", "show"]


class SellerInline(admin.TabularInline):
    model = Seller
    extra = 0
    fields = ["first_name", "last_initial", "parent_name", "parent_email", "parent_phone", "goal", "active", "code"]
    readonly_fields = ["code"]


@admin.action(description="Email the coordinator their dashboard link")
def email_coordinator(modeladmin, request, queryset):
    from . import emails
    base = emails.base_url(request)
    for f in queryset:
        e = emails.coordinator_welcome(f, base)
        if e.status == EmailLog.SENT:
            messages.success(request, f"Emailed {f.coordinator} ({f.coordinator_email}) the {f.group} dashboard link.")
        elif e.status == EmailLog.DEMO:
            messages.info(request, f"{f.group} is the demo - nothing sent. See Emails sent for what it would say.")
        else:
            messages.error(request, f"The email to {f.coordinator_email} failed: {e.error}")


class FundraiserForm(PictureForm):
    PICTURE_FIELD, PICTURE_KIND = "logo", "logo"

    class Meta:
        model = Fundraiser
        fields = "__all__"


@admin.register(Fundraiser)
class FundraiserAdmin(admin.ModelAdmin):
    form = FundraiserForm
    actions = [email_coordinator]
    list_display = ["group", "organization", "status", "sale_start", "sale_end", "is_demo", "dashboard"]
    list_filter = ["status", "is_demo"]
    search_fields = ["group", "organization", "coordinator", "coordinator_email"]
    inlines = [SellerInline]
    readonly_fields = ["links", "money", "join_code", "created", "current_logo"]

    @admin.display(description="logo")
    def current_logo(self, obj):
        return _preview(obj.logo if obj and obj.pk else None, 90)
    fieldsets = [
        ("Links to send", {"fields": ["links"]}),
        ("Group", {"fields": ["status", "group", "organization", "is_demo", ("color1", "color2")]}),
        ("Team logo (shows on their pages and flyers)", {"fields": ["current_logo", "upload", "remove_picture"]}),
        ("Coordinator", {"fields": ["coordinator", "coordinator_email", "coordinator_phone"]}),
        ("Dates and delivery", {"fields": [("sale_start", "sale_end"), ("pickup_date", "pickup_time"), "pickup_place",
                                           "delivery_address", "party_goal"]}),
        ("Totals so far", {"fields": ["money"]}),
        ("Record", {"fields": ["join_code", "created"]}),
    ]

    @admin.display(description="dashboard")
    def dashboard(self, obj):
        return format_html('<a href="{}" target="_blank">Open</a>', reverse("web:coordinator", args=[obj.token]))

    @admin.display(description="links")
    def links(self, obj):
        if not obj.pk:
            return "Save first."
        return format_html(
            '<p><b>Coordinator dashboard</b> (send only to the coordinator - it is their private page):<br>'
            '<a href="{0}" target="_blank">{0}</a></p><p><b>Seller sign-up link</b> (coordinator shares it with families):'
            '<br><a href="{1}" target="_blank">{1}</a></p><p><a href="{2}" target="_blank">Packing sheet</a> &nbsp; '
            '<a href="{3}" target="_blank">All flyers (PDF)</a></p>',
            reverse("web:coordinator", args=[obj.token]), reverse("web:join", args=[obj.join_code]),
            reverse("web:packing", args=[obj.token]), reverse("web:all_flyers", args=[obj.token]))

    @admin.display(description="totals")
    def money(self, obj):
        if not obj.pk:
            return "-"
        t = obj.totals()
        return format_html("{} pizzas, ${} sales. Team keeps ${}. Roundbelly's 60%: ${}; card orders credited ${}; "
                           "balance at delivery ${}.", t["pizzas"], f"{t['sales']:,.2f}", f"{t['share']:,.2f}",
                           f"{t['invoice']:,.2f}", f"{t['credit']:,.2f}", f"{t['balance']:,.2f}")


class OrderLineInline(admin.TabularInline):
    model = OrderLine
    extra = 0


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ["created", "fundraiser", "seller", "buyer_name", "pizzas", "total", "payment", "collected", "how"]
    list_filter = ["fundraiser", "payment", "collected", "how"]
    search_fields = ["buyer_name", "buyer_phone", "buyer_email", "seller__first_name"]
    inlines = [OrderLineInline]


@admin.register(EmailLog)
class EmailLogAdmin(admin.ModelAdmin):
    list_display = ["created", "kind", "to", "subject", "fundraiser", "status"]
    list_filter = ["status", "kind", "fundraiser"]
    search_fields = ["to", "subject"]
    readonly_fields = ["created", "kind", "to", "subject", "body", "fundraiser", "status", "error"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class CheckoutInline(admin.TabularInline):
    model = SquareCheckout
    extra = 0
    fields = ["created", "status", "amount", "fee", "paid_total", "card", "paid_at", "receipt"]
    readonly_fields = fields
    can_delete = False
    verbose_name_plural = "card payment attempts"

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="receipt")
    def receipt(self, obj):
        return format_html('<a href="{}" target="_blank">Square receipt</a>', obj.receipt_url) if obj.receipt_url else ""


@admin.register(PaymentRequest)
class PaymentRequestAdmin(admin.ModelAdmin):
    list_display = ["created", "name", "description", "amount", "status", "emailed_at", "paid_at"]
    list_filter = ["status"]
    search_fields = ["name", "email", "description"]
    inlines = [CheckoutInline]
    change_form_template = "admin/web/paymentrequest/change_form.html"
    fields = ["status", "name", "email", "description", "amount", "catering", "pay_link", "emailed_at", "paid_at",
              "paid_total"]
    readonly_fields = ["pay_link", "emailed_at", "paid_at", "paid_total", "catering"]

    def get_readonly_fields(self, request, obj=None):
        ro = list(self.readonly_fields)
        if obj and obj.status == PaymentRequest.PAID:
            ro += ["status", "amount", "name", "email", "description"]
        return ro

    @admin.display(description="customer's pay link")
    def pay_link(self, obj):
        if not obj.pk:
            return "Save first."
        return format_html('<a href="{0}" target="_blank">{0}</a>', reverse("web:pay", args=[obj.token]))

    def response_change(self, request, obj):
        if "_email" in request.POST:
            return self._email(request, obj)
        return super().response_change(request, obj)

    def response_add(self, request, obj, post_url_continue=None):
        if "_email" in request.POST:
            return self._email(request, obj)
        return super().response_add(request, obj, post_url_continue)

    def _email(self, request, obj):
        from . import emails
        if obj.status != PaymentRequest.OPEN:
            messages.error(request, "Only a pay link that's still waiting for payment can be emailed.")
        else:
            e = emails.payment_request(obj, emails.base_url(request))
            if e.status == EmailLog.SENT:
                messages.success(request, f"Emailed the pay link to {obj.email}.")
            else:
                messages.error(request, f"The email to {obj.email} failed: {e.error}")
        return redirect("admin:web_paymentrequest_change", obj.pk)


@admin.register(SquareCheckout)
class SquareCheckoutAdmin(admin.ModelAdmin):
    list_display = ["created", "kind", "who", "amount", "fee", "status", "card", "paid_at"]
    list_filter = ["status", "kind"]
    search_fields = ["buyer_name", "buyer_email", "payment_request__name", "payment_id"]
    readonly_fields = [f.name for f in SquareCheckout._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description="who")
    def who(self, obj):
        return obj.buyer_name or (obj.payment_request.name if obj.payment_request_id else "")



# ---------------------------------------------------------------- wholesale
from .wholesale import FLAVOR_CHOICES, SIZE_CHOICES  # noqa: E402


class WholesalePriceInline(admin.TabularInline):
    model = WholesalePrice
    extra = 0
    verbose_name_plural = ("special prices (leave empty to use the standard wholesale prices: Classics $5/$6/$7, "
                           "Specialties $6/$7/$8, The Works $7/$8/$9)")


@admin.action(description="Email a login invite (set-password link)")
def invite_stores(modeladmin, request, queryset):
    from . import emails
    base = emails.base_url(request)
    for c in queryset:
        if not c.active:
            messages.warning(request, f"{c.business} is turned off - tick Active first.")
            continue
        try:
            e = emails.wholesale_login_link(c, base)
        except ValueError as err:
            messages.error(request, f"{c.business}: {err}")
            continue
        if e.status == EmailLog.SENT:
            messages.success(request, f"Invite emailed to {c.business} ({c.email}).")
        else:
            messages.error(request, f"The invite to {c.email} failed: {e.error}")


@admin.action(description="Email sign proofs to the store")
def email_sign_proofs(modeladmin, request, queryset):
    if queryset.count() == 1:
        return redirect("admin:web_wholesalecustomer_signs_email", queryset.first().pk)
    from . import emails, store_signs
    base = emails.base_url(request)
    for c in queryset:
        e = emails.wholesale_signs(c, base, c.email, "", list(store_signs.PROOF_KINDS))
        if e and e.status == EmailLog.SENT:
            messages.success(request, f"Sign proofs emailed to {c.business} ({c.email}).")
        else:
            messages.error(request, f"Sign proofs to {c.business} failed: {getattr(e, 'error', 'no email address')}")


class SignProofsForm(forms.Form):
    to = forms.EmailField(label="Send to")
    note = forms.CharField(label="Your note (top of the email)", required=False,
                           widget=forms.Textarea(attrs={"rows": 4, "cols": 70}))
    kinds = forms.MultipleChoiceField(label="Signs to attach", widget=forms.CheckboxSelectMultiple)


class WholesaleCustomerForm(forms.ModelForm):
    carries_flavors = forms.MultipleChoiceField(label="Flavors they carry", choices=FLAVOR_CHOICES, required=False,
                                                widget=forms.CheckboxSelectMultiple,
                                                help_text="Only these show on their signs. None ticked = all flavors.")
    carries_sizes = forms.MultipleChoiceField(label="Sizes they carry", choices=SIZE_CHOICES, required=False,
                                              widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = WholesaleCustomer
        fields = "__all__"


@admin.register(WholesaleCustomer)
class WholesaleCustomerAdmin(admin.ModelAdmin):
    form = WholesaleCustomerForm
    list_display = ["business", "contact", "email", "phone", "active", "login", "orders_placed"]
    list_filter = ["active"]
    search_fields = ["business", "contact", "email", "phone"]
    inlines = [WholesalePriceInline]
    actions = [invite_stores, email_sign_proofs]
    readonly_fields = ["login", "invited_at", "signs"]
    fieldsets = [
        (None, {"fields": ["business", "contact", "email", "phone", "address", "delivery_notes", "active"]}),
        ("In-store signs", {"fields": ["carries_flavors", "carries_sizes", "signs"],
                            "description": "Tick what this store carries and press Save; the signs list only those "
                            "pizzas. The store can also print them from their login (Signs & posters)."}),
        ("Login", {"fields": ["login", "invited_at"], "description": "Tick the store on the list and choose "
                   "\"Email a login invite\" - they set their own password."}),
        ("Office only", {"fields": ["office_notes"]}),
    ]

    @admin.display(description="login")
    def login(self, obj):
        u = obj.user if obj and obj.pk else None
        if u is None:
            return "Not invited yet"
        if not u.has_usable_password():
            return "Invited, password not set yet"
        return f"Set up{(', last in ' + u.last_login.strftime('%b %-d, %Y')) if u.last_login else ''}"

    @admin.display(description="orders")
    def orders_placed(self, obj):
        return obj.orders.exclude(status=WholesaleOrder.CANCELLED).count()

    @admin.display(description="signs")
    def signs(self, obj):
        from .store_signs import KINDS
        if not obj or not obj.pk:
            return "Save the store first."
        opens = format_html_join(" ", '<a class="button" href="{}" target="_blank">{}</a>',
                                 ((reverse("admin:web_wholesalecustomer_sign", args=[obj.pk, k]), t)
                                  for k, (t, _, _) in KINDS.items()))
        return format_html('{}<p style="margin-top:12px"><a class="button default" href="{}">Email sign proofs to the '
                           'store</a></p>', opens, reverse("admin:web_wholesalecustomer_signs_email", args=[obj.pk]))

    def get_urls(self):
        from django.urls import path
        return [path("<int:pk>/sign/<str:kind>/", self.admin_site.admin_view(self.sign_view),
                     name="web_wholesalecustomer_sign"),
                path("<int:pk>/email-signs/", self.admin_site.admin_view(self.signs_email_view),
                     name="web_wholesalecustomer_signs_email")] + super().get_urls()

    def signs_email_view(self, request, pk):
        from django.template.response import TemplateResponse
        from . import emails, store_signs
        c = get_object_or_404(WholesaleCustomer, pk=pk)
        if not self.has_change_permission(request, c):
            raise PermissionDenied
        choices = [(k, store_signs.KINDS[k][0]) for k in store_signs.KINDS]
        initial = {"to": c.email, "kinds": list(store_signs.PROOF_KINDS),
                   "note": f"Thanks for carrying Roundbelly's! Here are some signs to let your shoppers know."}
        form = SignProofsForm(request.POST or None, initial=initial)
        form.fields["kinds"].choices = choices
        if request.method == "POST" and form.is_valid():
            e = emails.wholesale_signs(c, emails.base_url(request), form.cleaned_data["to"], form.cleaned_data["note"],
                                       form.cleaned_data["kinds"])
            if e and e.status == EmailLog.SENT:
                messages.success(request, f"Sign proofs emailed to {form.cleaned_data['to']}.")
            else:
                messages.error(request, f"The email failed: {getattr(e, 'error', '')} (it's saved under Email logs).")
            return redirect("admin:web_wholesalecustomer_change", c.pk)
        flavors, sizes = store_signs.carried(c)
        return TemplateResponse(request, "admin/web/wholesalecustomer/signs_email.html", {
            **self.admin_site.each_context(request), "opts": self.model._meta, "original": c, "form": form,
            "title": f"Email sign proofs to {c.business}", "flavors": [f["name"] for f in flavors],
            "gf": "gf" in sizes,
            "edit_link": reverse("admin:web_wholesalecustomer_change", args=[c.pk])})

    def sign_view(self, request, pk, kind):
        from .wholesale import sign_response
        return sign_response(kind, get_object_or_404(WholesaleCustomer, pk=pk))

    def save_model(self, request, obj, form, change):
        obj.email = obj.email.strip().lower()
        super().save_model(request, obj, form, change)
        if obj.user_id:
            from .wholesale import ensure_user
            try:
                ensure_user(obj)
            except ValueError as err:
                messages.error(request, str(err))


class WholesaleLineInline(admin.TabularInline):
    model = WholesaleOrderLine
    extra = 0
    fields = ["flavor", "size", "qty", "unit_price"]


def _ws_status(status, label):
    @admin.action(description=label)
    def act(modeladmin, request, queryset):
        n = queryset.update(status=status)
        messages.success(request, f"{n} order(s) marked {dict(WholesaleOrder.STATUSES)[status].lower()}.")
    act.__name__ = f"mark_{status}"
    return act


@admin.action(description="Mark paid")
def ws_mark_paid(modeladmin, request, queryset):
    n = queryset.update(paid=True)
    messages.success(request, f"{n} order(s) marked paid.")


@admin.register(WholesaleOrder)
class WholesaleOrderAdmin(admin.ModelAdmin):
    list_display = ["number", "customer", "created", "delivery_date", "pizzas", "total", "payment", "paid", "status"]
    list_filter = ["status", "payment", "paid", "customer"]
    search_fields = ["customer__business", "note"]
    date_hierarchy = "created"
    inlines = [WholesaleLineInline]
    actions = [_ws_status(WholesaleOrder.CONFIRMED, "Mark confirmed"),
               _ws_status(WholesaleOrder.DELIVERED, "Mark delivered"), ws_mark_paid,
               _ws_status(WholesaleOrder.CANCELLED, "Mark cancelled")]
    fields = ["customer", "status", "payment", "paid", "delivery_date", "note", "pizzas", "total", "created"]
    readonly_fields = ["created", "pizzas", "total"]
    autocomplete_fields = ["customer"]

    @admin.display(description="order", ordering="pk")
    def number(self, obj):
        return obj.number

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        o = form.instance
        lines = list(o.lines.all())
        o.pizzas = sum(l.qty for l in lines)
        o.total = sum((l.unit_price * l.qty for l in lines), 0)
        o.save(update_fields=["pizzas", "total"])



# ---------------------------------------------------------------- catering quotes
class QuoteLineInline(admin.TabularInline):
    model = QuoteLine
    extra = 1
    fields = ["description", "qty", "unit_price", "line_amount", "sort"]
    readonly_fields = ["line_amount"]

    @admin.display(description="amount")
    def line_amount(self, obj):
        return f"${obj.amount:,.2f}" if obj and obj.pk else ""

    def _locked(self, obj):
        return obj is not None and obj.status == CateringQuote.APPROVED

    def has_add_permission(self, request, obj=None):
        return not self._locked(obj)

    def has_change_permission(self, request, obj=None):
        return not self._locked(obj)

    def has_delete_permission(self, request, obj=None):
        return not self._locked(obj)


class QuoteDetailInline(admin.TabularInline):
    model = QuoteDetail
    extra = 2
    fields = ["label", "value", "sort"]
    verbose_name_plural = ("event details - napkins, plates, plasticware, toppings... (always editable, "
                           "even after they approve)")


class QuoteForm(forms.ModelForm):
    ADDON_CHOICES = [("breadsticks", "Breadsticks"), ("salad", "Salad bar"), ("donuts", "Mini donuts"),
                     ("cheesecake", "Cheesecake bar")]
    addons = forms.MultipleChoiceField(choices=ADDON_CHOICES, required=False, widget=forms.CheckboxSelectMultiple,
                                       label="add-ons")
    rebuild = forms.BooleanField(required=False, label="Rebuild the price lines",
                                 help_text="Tick after changing the style, guests, add-ons or extra hours to redo the "
                                           "lines from your price rules (your own lines are replaced).")

    class Meta:
        model = CateringQuote
        fields = "__all__"


@admin.action(description="Deposit paid by check (books the date)")
def quote_deposit_check(modeladmin, request, queryset):
    from . import quotes
    for q in queryset:
        if quotes.deposit_paid_by_check(q):
            messages.success(request, f"{q.number}: deposit marked paid and {q.event_date:%b %-d} booked.")
        else:
            messages.warning(request, f"{q.number}: no unpaid deposit (it has to be approved first, or it's already paid).")


@admin.action(description="Send the balance pay link now")
def quote_balance_now(modeladmin, request, queryset):
    from . import emails, quotes
    for q in queryset:
        pr = quotes.send_balance(q, emails.base_url(request))
        if pr:
            messages.success(request, f"{q.number}: balance link (${pr.amount:,.2f}) emailed to {q.email}.")
        else:
            messages.warning(request, f"{q.number}: the deposit has to be paid first.")


@admin.action(description="Mark not going ahead")
def quote_declined(modeladmin, request, queryset):
    n = queryset.exclude(status=CateringQuote.APPROVED).update(status=CateringQuote.DECLINED)
    messages.success(request, f"{n} quote(s) closed.")


@admin.register(CateringQuote)
class CateringQuoteAdmin(admin.ModelAdmin):
    form = QuoteForm
    list_display = ["number", "name", "event_type", "event_date", "total", "status", "sent_at", "money"]
    list_filter = ["status"]
    search_fields = ["name", "email", "event_type"]
    date_hierarchy = "event_date"
    inlines = [QuoteLineInline, QuoteDetailInline]
    actions = [quote_deposit_check, quote_balance_now, quote_declined]
    change_form_template = "admin/web/cateringquote/change_form.html"
    readonly_fields = ["totals", "customer_link", "sent_at", "approved_at", "approved_name", "money", "catering",
                       "event_sheet"]

    @admin.display(description="event sheet")
    def event_sheet(self, obj):
        if not obj or not obj.pk:
            return "Save first."
        return format_html('<a class="button" href="{}" target="_blank">Open the printable event sheet</a>',
                           reverse("admin:web_cateringquote_sheet", args=[obj.pk]))

    def get_urls(self):
        from django.urls import path
        return [path("<int:pk>/sheet/", self.admin_site.admin_view(self.sheet_view),
                     name="web_cateringquote_sheet")] + super().get_urls()

    def sheet_view(self, request, pk):
        from django.shortcuts import get_object_or_404, render
        q = get_object_or_404(CateringQuote.objects.select_related("deposit_request", "balance_request"), pk=pk)
        return render(request, "admin/web/cateringquote/sheet.html", {
            "q": q, "lines": q.lines.all(), "details": q.details.all(), "site": SiteSettings.get()})
    fieldsets = [
        ("Customer", {"fields": ["status", "name", "email", "phone", "catering"]}),
        ("Event", {"fields": ["event_type", ("event_date", "start_time"), "venue", "address"]}),
        ("Price", {"fields": ["style", "guests", "addons", "extra_hours", "rebuild", "tax_pct", "valid_until",
                              "totals"]}),
        ("What they see", {"fields": ["message", "customer_link", "sent_at", "approved_at", "approved_name", "money"]}),
        ("Event details for the crew", {"fields": ["event_sheet", "show_details", "crew_notes"],
                                        "description": "Fill in the detail rows at the bottom of the page."}),
    ]

    @admin.display(description="number", ordering="pk")
    def number(self, obj):
        return obj.number

    @admin.display(description="totals")
    def totals(self, obj):
        if not obj or not obj.pk:
            return "Save to see the totals."
        return format_html("Subtotal ${} + tax ${} = <strong>${}</strong><br>Deposit ${} &middot; balance ${} due {}",
                           f"{obj.subtotal:,.2f}", f"{obj.tax:,.2f}", f"{obj.total:,.2f}", f"{obj.deposit:,.2f}",
                           f"{obj.balance:,.2f}", obj.balance_due.strftime("%b %-d"))

    @admin.display(description="customer's quote page")
    def customer_link(self, obj):
        if not obj or not obj.pk:
            return "Save first."
        return format_html('<a href="{0}" target="_blank">{0}</a>', reverse("web:quote", args=[obj.token]))

    @admin.display(description="payments")
    def money(self, obj):
        if not obj or not obj.pk:
            return ""
        bits = []
        for label, pr in (("Deposit", obj.deposit_request), ("Balance", obj.balance_request)):
            if pr:
                bits.append(format_html('{} <a href="{}">${}</a>: {}', label,
                                        reverse("admin:web_paymentrequest_change", args=[pr.pk]),
                                        f"{pr.amount:,.2f}", pr.get_status_display()))
        return format_html_join_br(bits) or "Nothing yet"

    def get_changeform_initial_data(self, request):
        from datetime import timedelta
        from django.utils import timezone
        site = SiteSettings.get()
        return {"tax_pct": site.catering_tax_pct,
                "valid_until": timezone.localdate() + timedelta(days=site.quote_valid_days)}

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        q = form.instance
        from . import quotes
        if form.cleaned_data.get("rebuild") or (not change and not q.lines.exists()):
            quotes.rebuild_lines(q)
        else:
            q.recalc()
        if not change and not q.details.exists():
            quotes.default_details(q)

    def response_change(self, request, obj):
        if "_email" in request.POST:
            return self._email(request, obj)
        return super().response_change(request, obj)

    def response_add(self, request, obj, post_url_continue=None):
        if "_email" in request.POST:
            return self._email(request, obj)
        return super().response_add(request, obj, post_url_continue)

    def _email(self, request, obj):
        from . import emails, quotes
        obj.refresh_from_db()
        if obj.status in (CateringQuote.APPROVED, CateringQuote.DECLINED):
            messages.error(request, "This quote is already approved or closed, so it wasn't emailed.")
        elif not obj.lines.exists() or obj.total <= 0:
            messages.error(request, "Add at least one price line before emailing the quote.")
        else:
            e = quotes.send(obj, emails.base_url(request))
            if e.status == EmailLog.SENT:
                messages.success(request, f"Quote {obj.number} emailed to {obj.email}.")
            else:
                messages.error(request, f"The email to {obj.email} failed: {e.error}")
        return redirect("admin:web_cateringquote_change", obj.pk)


def format_html_join_br(bits):
    from django.utils.html import format_html_join
    return format_html_join(mark_safe("<br>"), "{}", ((b,) for b in bits))
