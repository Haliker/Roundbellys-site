from django.db import models
from django.utils import timezone


class SiteSettings(models.Model):
    """One row. Things Adam may want to change without a code update."""
    program_name = models.CharField("fundraising program name", max_length=60, default="Raise the Dough",
                                    help_text="Shown on the website. Never used in links or QR codes, so renaming is safe.")
    phone = models.CharField(max_length=30, default="574-309-6230")
    email = models.EmailField(default="adam@roundbellyspizza.com")
    address = models.CharField(max_length=200, default="20950 West Ireland Road, South Bend, IN 46614")
    tasting_place = models.CharField(max_length=100, default="Slice and Dice Game Cafe")
    tasting_days = models.CharField(max_length=100, default="Sundays, Mondays and Tuesdays")
    service_area = models.CharField(max_length=200, default="within about 75 minutes of South Bend")
    catering_tax_pct = models.DecimalField(
        "catering sales tax %", max_digits=5, decimal_places=3, default=7,
        help_text="Starting tax rate on new catering quotes (each quote can change it, e.g. Michigan events). "
                  "Check with your accountant whether a local food & beverage tax applies too.")
    quote_valid_days = models.PositiveSmallIntegerField("quotes good for (days)", default=14)
    facebook_url = models.URLField(blank=True)
    instagram_url = models.URLField(blank=True)
    share_image = models.ForeignKey(
        "Picture", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        help_text="The picture that shows when someone shares a link to the website (Facebook, texts, email). "
                  "Blank = the Pizza Bus picture.")

    class Meta:
        verbose_name = verbose_name_plural = "Website settings"

    def __str__(self):
        return "Website settings"

    @classmethod
    def get(cls):
        obj = cls.objects.first()
        return obj or cls.objects.create()


class Picture(models.Model):
    """An uploaded picture (event photo, team logo), stored in the database because Render's disk is wiped on
    every deploy. Kept in its own table so lists of events / fundraisers never load the picture bytes.
    A new upload makes a new Picture, so its address (/img/<pk>/) never shows an old copy."""
    data = models.BinaryField()
    content_type = models.CharField(max_length=40)
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    created = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Picture {self.pk} ({self.width}x{self.height})"

    @property
    def url(self):
        from django.urls import reverse
        return reverse("web:picture", args=[self.pk])


class Booking(models.Model):
    """Everything on the Bus's calendar. Public events show on the Events page; private catering only blocks the date."""
    PUBLIC, PRIVATE = "public", "private"
    KINDS = [(PUBLIC, "Public event (shows on the website)"), (PRIVATE, "Private catering (date shows as booked only)")]
    kind = models.CharField(max_length=10, choices=KINDS, default=PUBLIC)
    title = models.CharField(max_length=120, help_text="Public events: what people will see, e.g. 'Mishawaka Fall Festival'.")
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    venue = models.CharField("place name", max_length=120, blank=True)
    address = models.CharField(max_length=200, help_text="Street, city - used for directions.")
    description = models.TextField(blank=True, help_text="Public events only: a line or two shown on the website.")
    link = models.URLField(blank=True, help_text="Optional: the event's own page.")
    photo = models.OneToOneField(Picture, null=True, blank=True, editable=False, on_delete=models.SET_NULL,
                                 related_name="+")
    cancelled = models.BooleanField(default=False)
    from_request = models.ForeignKey("CateringRequest", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="bookings")
    notes = models.TextField("office notes", blank=True, help_text="Never shown on the website.")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date", "start_time"]
        verbose_name = "booking / event"
        verbose_name_plural = "Bookings & events"

    def __str__(self):
        return f"{self.date:%b %-d, %Y} - {self.title}"

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValidationError({"end_time": "End time has to be after the start time."})

    @classmethod
    def upcoming_public(cls):
        return cls.objects.filter(kind=cls.PUBLIC, cancelled=False, date__gte=timezone.localdate())

    @classmethod
    def booked_on(cls, day):
        return cls.objects.filter(date=day, cancelled=False).exists()


class CateringRequest(models.Model):
    NEW, CONTACTED, TASTING, QUOTED, BOOKED, LOST = "new", "contacted", "tasting", "quoted", "booked", "lost"
    STATUSES = [(NEW, "New"), (CONTACTED, "Contacted"), (TASTING, "Tasting set"), (QUOTED, "Quote sent"),
                (BOOKED, "Booked"), (LOST, "Not going ahead")]
    YES_NO = [("yes", "Yes"), ("no", "No")]
    VENUE = [("yes", "Yes"), ("no", "No"), ("unsure", "Not sure")]

    status = models.CharField(max_length=12, choices=STATUSES, default=NEW)
    name = models.CharField(max_length=100)
    email = models.EmailField()
    phone = models.CharField(max_length=30)
    event_type = models.CharField(max_length=60)
    event_date = models.DateField()
    start_time = models.TimeField()
    venue = models.CharField("place name", max_length=120, blank=True)
    address = models.CharField(max_length=200)
    style = models.CharField(max_length=10)
    guests = models.PositiveIntegerField()
    addons = models.JSONField(default=list, blank=True)
    extra_hours = models.PositiveSmallIntegerField(default=0)
    had_pizza = models.CharField("had our pizza before?", max_length=5, choices=YES_NO)
    venue_ok = models.CharField("venue meets the Bus's needs?", max_length=8, choices=VENUE)
    wants_tasting = models.BooleanField(default=False)
    tasting_when = models.CharField("good tasting days/times", max_length=120, blank=True)
    message = models.TextField(blank=True)
    # The estimate as shown when they sent it (worked out on the server)
    est_total = models.DecimalField(max_digits=10, decimal_places=2)
    est_deposit = models.DecimalField(max_digits=10, decimal_places=2)
    minimum_applied = models.BooleanField(default=False)
    date_was_booked = models.BooleanField(default=False, help_text="Something was already on the calendar that day.")
    office_notes = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)
    synced_at = models.DateTimeField(null=True, blank=True, help_text="When the ERP picked it up (later stage).")

    class Meta:
        ordering = ["-created"]
        verbose_name = "catering request"

    def __str__(self):
        return f"{self.name} - {self.event_type} {self.event_date:%b %-d, %Y} ({self.guests} guests)"

    @property
    def style_name(self):
        from .pricing import STYLES
        return STYLES.get(self.style, {}).get("name", self.style)

    @property
    def addon_names(self):
        from .pricing import ADDONS
        return [ADDONS[k]["name"] for k in self.addons if k in ADDONS]


class FundraiserInquiry(models.Model):
    NEW, CONTACTED, APPROVED, DECLINED = "new", "contacted", "approved", "declined"
    STATUSES = [(NEW, "New"), (CONTACTED, "Contacted"), (APPROVED, "Approved"), (DECLINED, "Not a fit")]
    status = models.CharField(max_length=10, choices=STATUSES, default=NEW)
    group = models.CharField("group or team", max_length=120)
    organization = models.CharField("school / club / church", max_length=120, blank=True)
    name = models.CharField("coordinator", max_length=100)
    email = models.EmailField()
    phone = models.CharField(max_length=30)
    sellers = models.PositiveIntegerField("about how many sellers")
    start_date = models.DateField("when you'd like the sale to start", null=True, blank=True)
    delivery_address = models.CharField("where we'd deliver", max_length=200, blank=True)
    color1 = models.CharField("team color 1", max_length=7, blank=True)
    color2 = models.CharField("team color 2", max_length=7, blank=True)
    message = models.TextField(blank=True)
    office_notes = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]
        verbose_name = "fundraiser application"

    def __str__(self):
        return f"{self.group} ({self.name})"


class ContactMessage(models.Model):
    TOPICS = [("general", "General question"), ("catering", "Catering"), ("fundraising", "Fundraising"),
              ("wholesale", "Wholesale / stocking our pizza"), ("event", "Have the Bus at a public event")]
    topic = models.CharField(max_length=12, choices=TOPICS, default="general")
    name = models.CharField(max_length=100)
    email = models.EmailField()
    phone = models.CharField(max_length=30, blank=True)
    business = models.CharField("business name", max_length=120, blank=True)
    message = models.TextField()
    handled = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.get_topic_display()}: {self.name}"


class Testimonial(models.Model):
    """Quotes from happy customers. Nothing shows until 'show' is ticked (get their OK first)."""
    PAGES = [("fundraising", "Fundraising page"), ("catering", "Catering page"), ("home", "Home page")]
    quote = models.TextField(help_text="Keep it short - one or two sentences, their exact words.")
    name = models.CharField(max_length=100)
    role = models.CharField(max_length=100, blank=True, help_text="e.g. Principal")
    organization = models.CharField(max_length=120, blank=True, help_text="e.g. Middlebury Elementary School")
    page = models.CharField(max_length=12, choices=PAGES, default="fundraising")
    show = models.BooleanField("show on the website", default=False,
                               help_text="Only tick this once they've said it's OK to use their words and name.")
    permission_note = models.CharField(max_length=200, blank=True, help_text="Who said OK and when (office only).")
    sort = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort", "id"]

    def __str__(self):
        return f"{self.name}: {self.quote[:50]}"

    @property
    def credit(self):
        return ", ".join(x for x in [self.name, self.role, self.organization] if x)


# ---------------------------------------------------------------- Fundraisers (Stage 3)
import secrets
from decimal import Decimal

CODE_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I - easy to read off a flyer


def new_code(n=5):
    return "".join(secrets.choice(CODE_LETTERS) for _ in range(n))


def new_token():
    return secrets.token_urlsafe(18)


class Fundraiser(models.Model):
    """One group's sale. Coordinators manage it through a private link - no passwords to remember."""
    SETUP, OPEN, CLOSED, DELIVERED = "setup", "open", "closed", "delivered"
    STATUSES = [(SETUP, "Getting ready"), (OPEN, "Selling"), (CLOSED, "Sale closed - making pizzas"),
                (DELIVERED, "Delivered and settled")]
    status = models.CharField(max_length=10, choices=STATUSES, default=SETUP)
    group = models.CharField("group or team", max_length=120)
    organization = models.CharField("school / club / church", max_length=120, blank=True)
    inquiry = models.ForeignKey("FundraiserInquiry", null=True, blank=True, on_delete=models.SET_NULL)
    coordinator = models.CharField("coordinator name", max_length=100)
    coordinator_email = models.EmailField()
    coordinator_phone = models.CharField(max_length=30, blank=True)
    sale_start = models.DateField()
    sale_end = models.DateField(help_text="Last day to order.")
    pickup_date = models.DateField(null=True, blank=True, help_text="When the pizzas get handed out (shows on flyers).")
    pickup_time = models.CharField(max_length=60, blank=True, help_text="e.g. 3:00 - 5:00 PM")
    pickup_place = models.CharField(max_length=160, blank=True, help_text="Where buyers get their pizzas (shows on flyers).")
    delivery_address = models.CharField("where we deliver", max_length=200, blank=True)
    party_goal = models.PositiveIntegerField("pizza party goal (pizzas)", null=True, blank=True,
                                             help_text="Leave blank if this sale doesn't have a party goal.")
    color1 = models.CharField("team color 1", max_length=7, default="#14284b")
    color2 = models.CharField("team color 2", max_length=7, default="#f2a900")
    logo = models.OneToOneField(Picture, null=True, blank=True, editable=False, on_delete=models.SET_NULL,
                                related_name="+")
    join_code = models.CharField(max_length=8, unique=True, default=new_code)
    token = models.CharField("coordinator link key", max_length=40, unique=True, default=new_token)
    is_demo = models.BooleanField(default=False, help_text="Demo fundraisers show a DEMO banner and take no real money.")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-sale_start"]

    def __str__(self):
        return f"{self.group} ({self.sale_start:%b %Y})"

    @property
    def ink_on_color1(self):
        """Black or white text, whichever reads better on team color 1."""
        h = (self.color1 or "#14284b").lstrip("#")
        try:
            r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
        except ValueError:
            return "#ffffff"
        lin = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
        lum = 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)
        return "#1b1714" if lum > 0.4 else "#ffffff"

    @property
    def taking_orders(self):
        """Orders only once the coordinator has opened the sale, until the last day."""
        from django.utils import timezone
        return self.status == self.OPEN and timezone.localdate() <= self.sale_end

    @property
    def can_join(self):
        """Families can sign up sellers while the sale is being set up and while it's open."""
        from django.utils import timezone
        return self.status in (self.SETUP, self.OPEN) and timezone.localdate() <= self.sale_end

    def lines(self):
        return OrderLine.objects.filter(order__fundraiser=self)

    def totals(self):
        from django.db.models import Count, Sum
        orders = self.orders.all()
        agg = orders.aggregate(sales=Sum("total"), pizzas=Sum("pizzas"), n=Count("id"))
        sales = agg["sales"] or Decimal("0")
        card = orders.filter(payment=Order.CARD).aggregate(s=Sum("total"))["s"] or Decimal("0")
        uncollected = orders.filter(collected=False).aggregate(s=Sum("total"))["s"] or Decimal("0")
        share = (sales * Decimal("0.40")).quantize(Decimal("0.01"))
        invoice = (sales * Decimal("0.60")).quantize(Decimal("0.01"))
        credit = (card * Decimal("0.97")).quantize(Decimal("0.01"))
        return {"sales": sales, "pizzas": agg["pizzas"] or 0, "orders": agg["n"], "card": card,
                "cash_check": sales - card, "uncollected": uncollected, "share": share, "invoice": invoice,
                "credit": credit, "balance": invoice - credit, "card_fee": card - credit,
                "sellers": self.sellers.filter(active=True).count()}


class Seller(models.Model):
    """A kid (or adult) selling. Public pages show first name + last initial only."""
    fundraiser = models.ForeignKey(Fundraiser, on_delete=models.CASCADE, related_name="sellers")
    first_name = models.CharField(max_length=40)
    last_initial = models.CharField(max_length=1, blank=True)
    parent_name = models.CharField("parent / guardian", max_length=100, blank=True)
    parent_email = models.EmailField(blank=True)
    parent_phone = models.CharField(max_length=30, blank=True)
    goal = models.PositiveSmallIntegerField("personal goal (pizzas)", default=10)
    code = models.CharField(max_length=8, unique=True, default=new_code, help_text="In their public order link.")
    token = models.CharField(max_length=40, unique=True, default=new_token, help_text="Their private seller page key.")
    active = models.BooleanField(default=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["first_name", "last_initial"]

    def __str__(self):
        return self.display

    @property
    def display(self):
        return f"{self.first_name} {self.last_initial}." if self.last_initial else self.first_name

    def sold(self):
        from django.db.models import Sum
        a = self.orders.aggregate(p=Sum("pizzas"), s=Sum("total"))
        return {"pizzas": a["p"] or 0, "sales": a["s"] or Decimal("0")}


class Order(models.Model):
    CASH, CHECK, CARD, LATER = "cash", "check", "card", "later"
    PAYMENTS = [(CASH, "Cash to the seller"), (CHECK, "Check to the seller"), (CARD, "Card online"),
                (LATER, "Will pay the seller")]
    ONLINE, LOGGED = "online", "logged"
    fundraiser = models.ForeignKey(Fundraiser, on_delete=models.CASCADE, related_name="orders")
    seller = models.ForeignKey(Seller, on_delete=models.PROTECT, related_name="orders")
    how = models.CharField(max_length=8, choices=[(ONLINE, "Buyer ordered online"), (LOGGED, "Seller entered it")], default=LOGGED)
    buyer_name = models.CharField(max_length=100)
    buyer_phone = models.CharField(max_length=30, blank=True)
    buyer_email = models.EmailField(blank=True)
    payment = models.CharField(max_length=6, choices=PAYMENTS, default=CASH)
    collected = models.BooleanField("money collected", default=False)
    pizzas = models.PositiveIntegerField(default=0)
    total = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    note = models.CharField(max_length=200, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.buyer_name} - {self.pizzas} pizzas (${self.total})"


class OrderLine(models.Model):
    SIZES = [("10", '10"'), ("12", '12"'), ("gf", 'Gluten-free 12"')]
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")
    flavor = models.CharField(max_length=20)
    size = models.CharField(max_length=2, choices=SIZES)
    qty = models.PositiveSmallIntegerField()
    unit_price = models.DecimalField(max_digits=6, decimal_places=2)

    class Meta:
        ordering = ["id"]

    @property
    def line_total(self):
        return self.unit_price * self.qty

    @property
    def flavor_name(self):
        from .content import FLAVORS
        return next((f["name"] for f in FLAVORS if f["slug"] == self.flavor), self.flavor)


class EmailLog(models.Model):
    """Every email the website sends (or would send, on the demo). Office: Emails sent."""
    WAITING, SENT, FAILED, DEMO = "waiting", "sent", "failed", "demo"
    STATUSES = [(WAITING, "Sending"), (SENT, "Sent"), (FAILED, "Failed"), (DEMO, "Demo - not sent")]
    KINDS = [("seller_welcome", "Seller page link to parent"), ("order_receipt", "Order receipt to buyer"),
             ("seller_new_order", "New order note to parent"), ("coordinator_welcome", "Dashboard link to coordinator"),
             ("group_message", "Coordinator message to families"), ("payment_request", "Pay link to customer"),
             ("payment_received", "Payment thank-you to customer"), ("office_payment", "Payment alert to office"),
             ("ws_invite", "Wholesale login invite"), ("ws_reset", "Wholesale password reset"),
             ("ws_order", "Wholesale order confirmation"), ("ws_office_order", "Wholesale order alert to office"),
             ("ws_signs", "In-store sign proofs to store"),
             ("quote_sent", "Catering quote to customer"), ("quote_approved", "Quote approved alert to office")]
    kind = models.CharField(max_length=24, choices=KINDS)
    to = models.EmailField()
    subject = models.CharField(max_length=200)
    body = models.TextField()
    fundraiser = models.ForeignKey(Fundraiser, null=True, blank=True, on_delete=models.SET_NULL, related_name="emails")
    status = models.CharField(max_length=8, choices=STATUSES, default=WAITING)
    error = models.CharField(max_length=300, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.subject} -> {self.to}"


# ---------------------------------------------------------------- Square payments
class PaymentRequest(models.Model):
    """Something the office asks a customer to pay online (a catering deposit, a balance...). The customer opens
    /pay/<token>/ - no login - and pays by card through Square (3% card fee added), or by check."""
    OPEN, PAID, CANCELLED = "open", "paid", "cancelled"
    STATUSES = [(OPEN, "Waiting for payment"), (PAID, "Paid"), (CANCELLED, "Cancelled")]
    status = models.CharField(max_length=10, choices=STATUSES, default=OPEN)
    catering = models.ForeignKey(CateringRequest, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="payment_requests")
    name = models.CharField("customer name", max_length=100)
    email = models.EmailField("customer email")
    description = models.CharField(max_length=200, help_text="What it's for, e.g. Deposit for your June 14 graduation party")
    amount = models.DecimalField(max_digits=9, decimal_places=2, help_text="Before the card fee.")
    token = models.CharField(max_length=40, unique=True, default=new_token)
    emailed_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    paid_total = models.DecimalField("paid in total (incl. card fee)", max_digits=9, decimal_places=2, null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]
        verbose_name = "payment request"

    def __str__(self):
        return f"{self.description} - ${self.amount:,.2f} ({self.get_status_display()})"


class SquareCheckout(models.Model):
    """One trip to Square's payment page. For a fundraiser buyer it holds the order until Square says it's paid -
    only then does a real Order get made, so unpaid card orders never show up anywhere."""
    FUNDRAISER, REQUEST = "fundraiser", "request"
    OPEN, PAID = "open", "paid"
    WHOLESALE = "wholesale"
    kind = models.CharField(max_length=12, choices=[(FUNDRAISER, "Fundraiser order"), (REQUEST, "Payment request"),
                                                    (WHOLESALE, "Wholesale order")])
    status = models.CharField(max_length=6, choices=[(OPEN, "Not paid (yet)"), (PAID, "Paid")], default=OPEN)
    token = models.CharField(max_length=40, unique=True, default=new_token)
    # fundraiser order waiting for payment
    seller = models.ForeignKey("Seller", null=True, blank=True, on_delete=models.PROTECT, related_name="checkouts")
    buyer_name = models.CharField(max_length=100, blank=True)
    buyer_phone = models.CharField(max_length=30, blank=True)
    buyer_email = models.EmailField(blank=True)
    note = models.CharField(max_length=200, blank=True)
    lines = models.JSONField(default=list, blank=True, help_text="[flavor, size, qty, unit price]")
    order = models.OneToOneField("Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="checkout")
    # wholesale order waiting for payment (uses lines / note above too)
    wholesale_customer = models.ForeignKey("WholesaleCustomer", null=True, blank=True, on_delete=models.PROTECT,
                                           related_name="checkouts")
    delivery_date = models.DateField(null=True, blank=True)
    wholesale_order = models.OneToOneField("WholesaleOrder", null=True, blank=True, on_delete=models.SET_NULL,
                                           related_name="checkout")
    # payment request
    payment_request = models.ForeignKey(PaymentRequest, null=True, blank=True, on_delete=models.CASCADE,
                                        related_name="checkouts")
    amount = models.DecimalField(max_digits=9, decimal_places=2, help_text="What it pays for (before any card fee).")
    fee = models.DecimalField("card fee charged", max_digits=9, decimal_places=2, default=0)
    link_id = models.CharField(max_length=80, blank=True)
    square_order_id = models.CharField(max_length=80, blank=True, db_index=True)
    url = models.URLField(max_length=500, blank=True)
    payment_id = models.CharField(max_length=80, blank=True)
    paid_total = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)
    card = models.CharField(max_length=60, blank=True)
    receipt_url = models.URLField(max_length=500, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]
        verbose_name = "card payment"

    def __str__(self):
        who = self.buyer_name or (self.payment_request.name if self.payment_request_id else "")
        return f"{who} ${self.amount + self.fee:,.2f} ({self.get_status_display()})"


# ---------------------------------------------------------------- wholesale (stores)
def _all_flavors():
    from .content import FLAVORS
    return [f["slug"] for f in FLAVORS]


def _main_sizes():
    return ["10", "12", "gf"]


class WholesaleCustomer(models.Model):
    """A store that buys frozen pizzas. Logs in at /wholesale/login/ with its email (a plain, non-office Django user)."""
    business = models.CharField("business name", max_length=120)
    contact = models.CharField("contact name", max_length=100, blank=True)
    email = models.EmailField("login email", unique=True, help_text="They log in with this. Invite them from the list.")
    phone = models.CharField(max_length=30, blank=True)
    address = models.CharField("delivery address", max_length=200, blank=True)
    delivery_notes = models.CharField(max_length=200, blank=True, help_text="Shown to them, e.g. Tuesdays, back door")
    office_notes = models.TextField(blank=True)
    active = models.BooleanField(default=True, help_text="Untick to stop them logging in and ordering.")
    user = models.OneToOneField("auth.User", null=True, blank=True, editable=False, on_delete=models.SET_NULL,
                                related_name="wholesale")
    invited_at = models.DateTimeField(null=True, blank=True, editable=False)
    carries_flavors = models.JSONField("flavors they carry", default=_all_flavors, blank=True,
                                       help_text="Used on their in-store signs (poster, shelf talkers, window cling).")
    carries_sizes = models.JSONField("sizes they carry", default=_main_sizes, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["business"]
        verbose_name = "wholesale customer"

    def __str__(self):
        return self.business

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower()
        super().save(*args, **kwargs)

    def own_prices(self):
        return {(p.flavor, p.size): p.price for p in self.prices.all()}


def _flavor_choices():
    from .content import FLAVORS
    return [(f["slug"], f["name"]) for f in FLAVORS]


class WholesalePrice(models.Model):
    """This store's own price for one flavor + size (instead of the standard wholesale price)."""
    customer = models.ForeignKey(WholesaleCustomer, on_delete=models.CASCADE, related_name="prices")
    flavor = models.CharField(max_length=20, choices=_flavor_choices)
    size = models.CharField(max_length=3, choices=[("10", '10"'), ("12", '12"'), ("gf", 'GF 12"')])
    price = models.DecimalField(max_digits=7, decimal_places=2)

    class Meta:
        unique_together = [("customer", "flavor", "size")]
        verbose_name = "special price"


class WholesaleOrder(models.Model):
    NEW, CONFIRMED, DELIVERED, CANCELLED = "new", "confirmed", "delivered", "cancelled"
    STATUSES = [(NEW, "New"), (CONFIRMED, "Confirmed"), (DELIVERED, "Delivered"), (CANCELLED, "Cancelled")]
    CARD, DELIVERY = "card", "delivery"
    PAYMENTS = [(CARD, "Paid by card online"), (DELIVERY, "Pay on delivery")]
    customer = models.ForeignKey(WholesaleCustomer, on_delete=models.PROTECT, related_name="orders")
    status = models.CharField(max_length=10, choices=STATUSES, default=NEW)
    payment = models.CharField(max_length=10, choices=PAYMENTS)
    paid = models.BooleanField(default=False)
    delivery_date = models.DateField("delivery date asked for", null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)
    pizzas = models.PositiveIntegerField(default=0)
    total = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]
        verbose_name = "wholesale order"

    def __str__(self):
        return f"{self.number} - {self.customer}"

    @property
    def number(self):
        return f"W{1000 + self.pk}" if self.pk else "W(new)"


class WholesaleOrderLine(models.Model):
    order = models.ForeignKey(WholesaleOrder, on_delete=models.CASCADE, related_name="lines")
    flavor = models.CharField(max_length=20)
    size = models.CharField(max_length=3, choices=[("10", '10"'), ("12", '12"'), ("gf", 'GF 12"')])
    qty = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=7, decimal_places=2)

    @property
    def flavor_name(self):
        from .content import FLAVORS
        return next((f["name"] for f in FLAVORS if f["slug"] == self.flavor), self.flavor)

    @property
    def line_total(self):
        return self.unit_price * self.qty



# ---------------------------------------------------------------- catering quotes
class CateringQuote(models.Model):
    """A priced quote for a catering event. Emailed as a link (/quote/<token>/); the customer approves it there and
    goes straight to the deposit pay page. Deposit paid = date booked; the balance link goes out by itself
    7 days before the event."""
    DRAFT, SENT, APPROVED, DECLINED = "draft", "sent", "approved", "declined"
    STATUSES = [(DRAFT, "Draft (not sent)"), (SENT, "Sent - waiting for them"), (APPROVED, "Approved"),
                (DECLINED, "Not going ahead")]
    status = models.CharField(max_length=10, choices=STATUSES, default=DRAFT)
    catering = models.ForeignKey(CateringRequest, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="quotes")
    name = models.CharField("customer name", max_length=100)
    email = models.EmailField("customer email")
    phone = models.CharField(max_length=30, blank=True)
    event_type = models.CharField(max_length=60, help_text="e.g. Rehearsal dinner")
    event_date = models.DateField()
    start_time = models.TimeField("serving starts")
    venue = models.CharField("place name", max_length=120, blank=True)
    address = models.CharField(max_length=200, blank=True)
    style = models.CharField(max_length=10, choices=[("truck", "Food Truck Style"), ("buffet", "Buffet Style")],
                             default="truck")
    guests = models.PositiveIntegerField(default=0)
    addons = models.JSONField(default=list, blank=True)
    extra_hours = models.PositiveSmallIntegerField(default=0)
    message = models.TextField("personal note", blank=True,
                               help_text="Shown at the top of their quote, e.g. Thanks for thinking of us...")
    tax_pct = models.DecimalField("sales tax %", max_digits=5, decimal_places=3, default=7)
    valid_until = models.DateField("quote good until")
    token = models.CharField(max_length=40, unique=True, default=new_token)
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    tax = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    deposit = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    sent_at = models.DateTimeField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_name = models.CharField("approved by (typed name)", max_length=100, blank=True)
    crew_notes = models.TextField("crew notes", blank=True,
                                  help_text="Office and crew only - never shown to the customer. Parking, who to ask for, "
                                            "allergies, timing...")
    show_details = models.BooleanField("show event details on their quote", default=True,
                                       help_text="Lets the customer check napkin colors etc. Crew notes are never shown.")
    deposit_request = models.OneToOneField("PaymentRequest", null=True, blank=True, on_delete=models.SET_NULL,
                                           related_name="deposit_for")
    balance_request = models.OneToOneField("PaymentRequest", null=True, blank=True, on_delete=models.SET_NULL,
                                           related_name="balance_for")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]
        verbose_name = "catering quote"

    def __str__(self):
        return f"{self.number} - {self.name}, {self.event_type} {self.event_date:%b %-d, %Y}"

    @property
    def number(self):
        return f"Q{1000 + self.pk}" if self.pk else "Q(new)"

    @property
    def balance(self):
        return self.total - self.deposit

    @property
    def balance_due(self):
        from datetime import timedelta
        from .pricing import BALANCE_DAYS
        return self.event_date - timedelta(days=BALANCE_DAYS)

    @property
    def style_name(self):
        return dict(self._meta.get_field("style").choices).get(self.style, self.style)

    @property
    def service_hours(self):
        return (2 if self.style == "truck" else 3) + (self.extra_hours or 0)

    @property
    def expired(self):
        from django.utils import timezone
        return self.status == self.SENT and self.valid_until < timezone.localdate()

    @property
    def deposit_paid(self):
        return bool(self.deposit_request_id and self.deposit_request.status == "paid")

    def recalc(self, save=True):
        from .pricing import DEPOSIT_PCT, money
        lines = list(self.lines.all()) if self.pk else []
        self.subtotal = money(sum((l.amount for l in lines), Decimal("0")))
        self.tax = money(self.subtotal * self.tax_pct / 100)
        self.total = self.subtotal + self.tax
        self.deposit = money(self.total * DEPOSIT_PCT)
        if save:
            self.save(update_fields=["subtotal", "tax", "total", "deposit"])


def _usd(x):
    x = Decimal(x)
    return f"-${-x:,.2f}" if x < 0 else f"${x:,.2f}"


class QuoteLine(models.Model):
    quote = models.ForeignKey(CateringQuote, on_delete=models.CASCADE, related_name="lines")
    description = models.CharField(max_length=200)
    qty = models.DecimalField(max_digits=8, decimal_places=2, default=1)
    unit_price = models.DecimalField("price each", max_digits=9, decimal_places=2,
                                     help_text="Negative for a discount.")
    sort = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort", "pk"]
        verbose_name = "line"

    @property
    def amount(self):
        from .pricing import money
        return money(self.qty * self.unit_price)

    @property
    def amount_usd(self):
        return _usd(self.amount)

    @property
    def unit_usd(self):
        return _usd(self.unit_price)


class QuoteDetail(models.Model):
    """One event detail for the crew: Napkins = Navy, Donut sprinkles = Rainbow..."""
    quote = models.ForeignKey(CateringQuote, on_delete=models.CASCADE, related_name="details")
    label = models.CharField(max_length=80)
    value = models.CharField(max_length=300, blank=True)
    sort = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort", "pk"]
        verbose_name = "event detail"

    def __str__(self):
        return f"{self.label}: {self.value}"
