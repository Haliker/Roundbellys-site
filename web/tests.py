from datetime import date, time, timedelta
from decimal import Decimal as D

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import pricing
from .models import Booking, CateringRequest, ContactMessage, FundraiserInquiry, SiteSettings


class PricingTest(TestCase):
    def test_minimum_applies_to_the_total_with_addons(self):
        # 70 guests Food Truck = $1,050 -> billed $1,500; breadsticks = $1,400, still the $1,500 minimum
        e = pricing.estimate("truck", 70)
        self.assertTrue(e["minimum_applies"])
        self.assertEqual(e["total"], D("1500"))
        e = pricing.estimate("truck", 70, ["breadsticks"])
        self.assertEqual(e["food"], D("1400"))
        self.assertEqual(e["total"], D("1500"))
        # mini donuts instead: $1,540, over the minimum
        e = pricing.estimate("truck", 70, ["donuts"])
        self.assertFalse(e["minimum_applies"])
        self.assertEqual(e["total"], D("1540"))

    def test_the_120_guest_example(self):
        e = pricing.estimate("truck", 120, ["breadsticks", "donuts"], event_date=date(2027, 6, 12))
        self.assertEqual(e["total"], D("3240"))
        self.assertEqual(e["deposit"], D("810.00"))
        self.assertEqual(e["balance"], D("2430.00"))
        self.assertEqual(e["balance_due"], date(2027, 6, 5))

    def test_buffet_minimum_and_extra_hours(self):
        e = pricing.estimate("buffet", 60, extra_hours=1)
        self.assertEqual(e["food"], D("1200"))
        self.assertEqual(e["total"], D("2200"))  # $2,000 minimum + one $200 hour
        self.assertEqual(e["service_hours"], 4)

    def test_suggestions_say_which_addons_are_free(self):
        sugs = {s["key"]: s for s in pricing.estimate("truck", 70)["suggestions"]}
        self.assertTrue(sugs["breadsticks"]["free"])
        self.assertEqual(sugs["donuts"]["extra"], D("40"))
        self.assertEqual(pricing.estimate("truck", 200)["suggestions"], [])

    def test_unknown_addons_and_silly_numbers_are_ignored(self):
        e = pricing.estimate("truck", 999999, ["lobster"], extra_hours=99)
        self.assertEqual(e["addons"], [])
        self.assertEqual(e["guests"], pricing.MAX_GUESTS)
        self.assertEqual(e["extra_hours"], pricing.MAX_EXTRA_HOURS)


@override_settings(OFFICE_EMAIL="office@example.com")
class CateringFormTest(TestCase):
    def post(self, **over):
        data = {"style": "truck", "guests": "70", "addons": ["breadsticks"], "extra_hours": "0",
                "event_type": "Graduation party", "event_date": (timezone.localdate() + timedelta(days=30)).isoformat(),
                "start_time": "17:00", "venue": "", "address": "123 Main St, Mishawaka, IN", "had_pizza": "no",
                "venue_ok": "unsure", "name": "Pat Doe", "email": "pat@example.com", "phone": "(574) 555-1234",
                "message": "", "website": ""}
        data.update(over)
        return self.client.post(reverse("web:catering"), data)

    def test_request_is_saved_priced_on_the_server_and_office_told(self):
        r = self.post()
        self.assertRedirects(r, reverse("web:thanks", args=["catering"]))
        req = CateringRequest.objects.get()
        self.assertEqual(req.est_total, D("1500"))
        self.assertTrue(req.minimum_applied)
        self.assertEqual(req.est_deposit, D("375.00"))
        self.assertEqual(req.phone, "574-555-1234")
        self.assertEqual(req.addons, ["breadsticks"])
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Graduation party", mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].to, ["office@example.com"])

    def test_booked_date_is_flagged(self):
        day = timezone.localdate() + timedelta(days=30)
        Booking.objects.create(kind=Booking.PRIVATE, title="Smith wedding", date=day, start_time=time(16),
                               end_time=time(19), address="x")
        self.post(event_date=day.isoformat())
        self.assertTrue(CateringRequest.objects.get().date_was_booked)
        j = self.client.get(reverse("web:date_check"), {"date": day.isoformat()}).json()
        self.assertTrue(j["booked"])
        self.assertFalse(self.client.get(reverse("web:date_check"), {"date": (day + timedelta(days=1)).isoformat()}).json()["booked"])

    def test_bad_input_shows_errors(self):
        r = self.post(phone="123", guests="0", event_date=timezone.localdate().isoformat())
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "10-digit phone")
        self.assertContains(r, "how many guests")
        self.assertContains(r, "from tomorrow on")
        self.assertFalse(CateringRequest.objects.exists())

    def test_bots_are_quietly_dropped(self):
        r = self.post(website="http://spam.example")
        self.assertRedirects(r, reverse("web:thanks", args=["catering"]))
        self.assertFalse(CateringRequest.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_quick_ticket_values_carry_over(self):
        r = self.client.get(reverse("web:catering"), {"style": "buffet", "guests": "150"})
        self.assertContains(r, 'value="150"')


class OtherFormsTest(TestCase):
    def test_fundraiser_application(self):
        r = self.client.post(reverse("web:fundraising"), {
            "group": "Lakeville Wrestling", "organization": "", "name": "Coach K", "email": "k@example.com",
            "phone": "574 555 9876", "sellers": "40", "start_date": "", "delivery_address": "", "color1": "#14284B",
            "color2": "#F2A900", "message": "", "website": ""})
        self.assertRedirects(r, reverse("web:thanks", args=["fundraising"]))
        f = FundraiserInquiry.objects.get()
        self.assertEqual(f.color1, "#14284b")
        self.assertEqual(f.phone, "574-555-9876")

    def test_contact_message(self):
        r = self.client.post(reverse("web:contact"), {"topic": "wholesale", "name": "Gas Stop", "email": "g@example.com",
                                                      "phone": "", "business": "Gas Stop", "message": "Can we carry you?",
                                                      "website": ""})
        self.assertRedirects(r, reverse("web:thanks", args=["contact"]))
        self.assertEqual(ContactMessage.objects.get().topic, "wholesale")


class PagesTest(TestCase):
    def test_every_page_opens(self):
        for name in ["home", "catering", "events", "menu", "fundraising", "wholesale", "about", "contact"]:
            r = self.client.get(reverse(f"web:{name}"))
            self.assertEqual(r.status_code, 200, name)
        self.assertEqual(self.client.get(reverse("web:thanks", args=["catering"])).status_code, 200)

    def test_only_upcoming_public_events_show(self):
        today = timezone.localdate()
        Booking.objects.create(kind=Booking.PUBLIC, title="Mishawaka Fall Fest", date=today + timedelta(days=5),
                               start_time=time(11), end_time=time(15), address="Mishawaka, IN")
        Booking.objects.create(kind=Booking.PRIVATE, title="Secret wedding", date=today + timedelta(days=6),
                               start_time=time(11), end_time=time(15), address="x")
        Booking.objects.create(kind=Booking.PUBLIC, title="Old festival", date=today - timedelta(days=5),
                               start_time=time(11), end_time=time(15), address="x")
        Booking.objects.create(kind=Booking.PUBLIC, title="Rained out", date=today + timedelta(days=7),
                               start_time=time(11), end_time=time(15), address="x", cancelled=True)
        for url in [reverse("web:events"), reverse("web:home")]:
            r = self.client.get(url)
            self.assertContains(r, "Mishawaka Fall Fest")
            for hidden in ["Secret wedding", "Old festival", "Rained out"]:
                self.assertNotContains(r, hidden)

    def test_program_name_comes_from_settings(self):
        s = SiteSettings.get()
        s.program_name = "Dough for Your Team"
        s.save()
        self.assertContains(self.client.get(reverse("web:fundraising")), "Dough for Your Team")

    def test_old_wix_addresses_redirect(self):
        self.assertRedirects(self.client.get("/shop"), "/fundraising/", status_code=301)
        self.assertRedirects(self.client.get("/wholesale-shop"), "/wholesale/", status_code=301)

    def test_office_needs_a_login(self):
        r = self.client.get("/office/")
        self.assertEqual(r.status_code, 302)


class TestimonialTest(TestCase):
    def test_quotes_only_show_once_ticked(self):
        from .models import Testimonial
        t = Testimonial.objects.get(organization="Middlebury Elementary School")
        self.assertFalse(t.show)
        self.assertNotContains(self.client.get(reverse("web:fundraising")), "without any hesitation")
        t.show = True
        t.save()
        r = self.client.get(reverse("web:fundraising"))
        self.assertContains(r, "without any hesitation")
        self.assertContains(r, "Marion Hostetler, Principal, Middlebury Elementary School")
        self.assertNotContains(self.client.get(reverse("web:catering")), "without any hesitation")


class FundraiserFlowTest(TestCase):
    def setUp(self):
        from .models import Fundraiser
        today = timezone.localdate()
        self.f = Fundraiser.objects.create(group="Test Tigers", coordinator="Coach", coordinator_email="c@example.com",
                                           sale_start=today, sale_end=today + timedelta(days=10), status="open",
                                           party_goal=100, color1="#000000", color2="#ff6a13")

    def join(self, **over):
        data = {"first_name": "jake", "last_initial": "s", "parent_name": "Amy Sullivan", "parent_email": "amy@example.com",
                "parent_phone": "5745550110", "goal": "20", "website": ""}
        data.update(over)
        return self.client.post(reverse("web:join", args=[self.f.join_code.lower()]), data)

    def test_family_signs_up_and_lands_on_their_seller_page(self):
        r = self.join()
        s = self.f.sellers.get()
        self.assertRedirects(r, reverse("web:seller_home", args=[s.token]))
        self.assertEqual((s.first_name, s.last_initial, s.parent_phone), ("Jake", "S", "574-555-0110"))
        page = self.client.get(reverse("web:seller_home", args=[s.token]))
        self.assertContains(page, reverse("web:order_page", args=[s.code]))
        self.assertContains(page, "<svg")  # QR code

    def test_buyer_orders_online_and_prices_come_from_the_server(self):
        self.join()
        s = self.f.sellers.get()
        url = reverse("web:order_page", args=[s.code])
        page = self.client.get(url)
        self.assertContains(page, "Jake S.")
        self.assertNotContains(page, "Sullivan")  # parent / last name never public
        r = self.client.post(url, {"q_deluxe_gf": "2", "q_cheese_10": "1", "q_pepperoni_12": "abc",
                                   "buyer_name": "Grandma", "buyer_phone": "", "buyer_email": "", "payment": "later",
                                   "website": ""})
        self.assertRedirects(r, reverse("web:order_thanks", args=[s.code]))
        from .models import Order
        o = Order.objects.get()
        self.assertEqual((o.pizzas, o.total, o.how, o.collected), (3, D("42"), "online", False))
        self.assertContains(self.client.get(reverse("web:order_thanks", args=[s.code])), "Grandma")
        # someone else's browser can't see that order
        from django.test import Client
        self.assertNotContains(Client().get(reverse("web:order_thanks", args=[s.code])), "Grandma")

    def test_card_only_offered_on_the_demo(self):
        self.join()
        s = self.f.sellers.get()
        r = self.client.post(reverse("web:order_page", args=[s.code]), {
            "q_cheese_10": "1", "buyer_name": "X", "payment": "card", "website": ""})
        self.assertEqual(r.status_code, 200)  # refused: not a choice on a real sale yet

    def test_empty_order_is_refused(self):
        self.join()
        s = self.f.sellers.get()
        r = self.client.post(reverse("web:order_page", args=[s.code]), {"buyer_name": "X", "payment": "later", "website": ""})
        self.assertContains(r, "Pick at least one pizza")

    def test_seller_logs_cash_order_then_marks_later_one_paid(self):
        from .models import Order
        self.join()
        s = self.f.sellers.get()
        self.client.post(reverse("web:seller_log", args=[s.token]), {
            "q_carnivore_12": "2", "buyer_name": "Uncle Dave", "payment": "later", "website": ""})
        o = Order.objects.get()
        self.assertFalse(o.collected)
        self.client.post(reverse("web:seller_home", args=[s.token]),
                         {"action": "collected", "order": o.pk, "value": "1", "paid_with": "check"})
        o.refresh_from_db()
        self.assertEqual((o.collected, o.payment), (True, "check"))

    def test_coordinator_totals_and_settlement(self):
        from .models import Order, OrderLine, Seller
        s = Seller.objects.create(fundraiser=self.f, first_name="Ava")
        for pay, total in [("card", 100), ("cash", 200), ("later", 50)]:
            o = Order.objects.create(fundraiser=self.f, seller=s, buyer_name="b", payment=pay, total=total, pizzas=5,
                                     collected=pay != "later")
            OrderLine.objects.create(order=o, flavor="cheese", size="10", qty=5, unit_price=10)
        t = self.f.totals()
        self.assertEqual(t["sales"], D("350"))
        self.assertEqual(t["share"], D("140.00"))
        self.assertEqual(t["invoice"], D("210.00"))
        self.assertEqual(t["credit"], D("97.00"))
        self.assertEqual(t["balance"], D("113.00"))
        self.assertEqual(t["uncollected"], D("50"))
        page = self.client.get(reverse("web:coordinator", args=[self.f.token]))
        self.assertContains(page, "$113.00")
        self.assertContains(page, "15</strong> of 100")
        packing = self.client.get(reverse("web:packing", args=[self.f.token]))
        self.assertContains(packing, "Ava")
        self.assertContains(packing, "15")

    def test_coordinator_adds_sellers_and_downloads_flyers(self):
        r = self.client.post(reverse("web:coordinator", args=[self.f.token]),
                             {"action": "add_sellers", "names": "Jake Sullivan\nmaria lopez\n\n"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(sorted(s.display for s in self.f.sellers.all()), ["Jake S.", "Maria L."])
        pdf = self.client.get(reverse("web:all_flyers", args=[self.f.token]))
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF"))

    def test_closed_sale_takes_no_orders_or_signups(self):
        from .models import Order
        self.join()
        s = self.f.sellers.get()
        self.f.status = "closed"
        self.f.save()
        self.assertContains(self.client.get(reverse("web:order_page", args=[s.code])), "This sale has ended")
        self.client.post(reverse("web:order_page", args=[s.code]), {"q_cheese_10": "1", "buyer_name": "X", "payment": "later"})
        self.assertFalse(Order.objects.exists())
        self.join(first_name="Late")
        self.assertEqual(self.f.sellers.count(), 1)

    def test_wrong_links_are_not_found(self):
        self.assertEqual(self.client.get(reverse("web:coordinator", args=["nope"])).status_code, 404)
        self.assertEqual(self.client.get(reverse("web:seller_home", args=["nope"])).status_code, 404)
        self.assertEqual(self.client.get(reverse("web:order_page", args=["ZZZZZ"])).status_code, 404)

    def test_demo_command(self):
        from django.core.management import call_command
        from io import StringIO
        from .models import Fundraiser
        call_command("make_demo_fundraiser", stdout=StringIO())
        call_command("make_demo_fundraiser", "--reset", stdout=StringIO())
        demo = Fundraiser.objects.get(is_demo=True)
        self.assertGreater(demo.totals()["pizzas"], 50)
        self.assertContains(self.client.get(reverse("web:coordinator", args=[demo.token])), "Demo fundraiser")


class SetupStageTest(TestCase):
    def test_families_can_join_before_the_sale_opens_but_orders_wait(self):
        from .models import Fundraiser, Order
        today = timezone.localdate()
        f = Fundraiser.objects.create(group="G", coordinator="C", coordinator_email="c@example.com", sale_start=today,
                                      sale_end=today + timedelta(days=5))  # status = setup
        self.client.post(reverse("web:join", args=[f.join_code]), {"first_name": "Ann", "parent_name": "P",
                         "parent_email": "p@example.com", "goal": "5", "website": ""})
        s = f.sellers.get()
        self.assertContains(self.client.get(reverse("web:order_page", args=[s.code])), "Orders open soon")
        self.client.post(reverse("web:order_page", args=[s.code]), {"q_cheese_10": "1", "buyer_name": "X", "payment": "later"})
        self.assertFalse(Order.objects.exists())
        self.client.post(reverse("web:coordinator", args=[f.token]), {"action": "open"})
        self.client.post(reverse("web:order_page", args=[s.code]), {"q_cheese_10": "1", "buyer_name": "X", "payment": "later", "website": ""})
        self.assertEqual(Order.objects.count(), 1)


class EmailAndImportTest(TestCase):
    def setUp(self):
        from .models import Fundraiser
        today = timezone.localdate()
        self.f = Fundraiser.objects.create(group="Test Tigers", coordinator="Coach Kim", coordinator_email="kim@example.com",
                                           sale_start=today, sale_end=today + timedelta(days=10), status="open",
                                           pickup_date=today + timedelta(days=20), pickup_place="Gym")
        self.dash = reverse("web:coordinator", args=[self.f.token])

    def test_signup_emails_the_parent_their_links(self):
        self.client.post(reverse("web:join", args=[self.f.join_code]), {
            "first_name": "jake", "last_initial": "s", "parent_name": "Amy", "parent_email": "amy@example.com",
            "parent_phone": "", "goal": "10", "website": ""})
        s = self.f.sellers.get()
        self.assertEqual(len(mail.outbox), 1)
        m = mail.outbox[0]
        self.assertEqual(m.to, ["amy@example.com"])
        self.assertEqual(m.reply_to, ["kim@example.com"])
        self.assertIn("Jake's seller page", m.subject)
        self.assertIn(reverse("web:seller_home", args=[s.token]), m.body)
        self.assertIn(reverse("web:order_page", args=[s.code]), m.body)
        self.assertNotIn("&#x27;", m.body + m.subject)  # plain text isn't HTML-escaped
        self.assertIn(reverse("web:seller_flyer", args=[s.token]), m.alternatives[0][0])
        self.assertEqual(self.f.emails.get().status, "sent")

    def test_online_order_sends_receipt_and_tells_the_parent(self):
        from .models import Seller
        s = Seller.objects.create(fundraiser=self.f, first_name="Jake", last_initial="S", parent_email="amy@example.com")
        self.client.post(reverse("web:order_page", args=[s.code]), {
            "q_cheese_10": "2", "buyer_name": "Grandma", "buyer_email": "gma@example.com", "payment": "later",
            "website": ""})
        to = {m.to[0]: m for m in mail.outbox}
        self.assertEqual(set(to), {"gma@example.com", "amy@example.com"})
        self.assertIn("$20.00", to["gma@example.com"].body)
        self.assertIn("pay Jake", to["gma@example.com"].body)
        self.assertIn("Grandma", to["amy@example.com"].subject)
        self.assertEqual(to["amy@example.com"].reply_to, ["gma@example.com"])

    def test_paper_order_receipt_only_when_email_given_and_no_note_to_parent(self):
        from .models import Seller
        s = Seller.objects.create(fundraiser=self.f, first_name="Jake", parent_email="amy@example.com")
        self.client.post(reverse("web:seller_log", args=[s.token]), {
            "q_cheese_10": "1", "buyer_name": "Neighbor", "buyer_email": "", "payment": "cash", "website": ""})
        self.assertEqual(len(mail.outbox), 0)
        self.client.post(reverse("web:seller_log", args=[s.token]), {
            "q_cheese_10": "1", "buyer_name": "Aunt", "buyer_email": "aunt@example.com", "payment": "cash", "website": ""})
        self.assertEqual([m.to for m in mail.outbox], [["aunt@example.com"]])
        self.assertIn("Paid to Jake", mail.outbox[0].body)

    def _upload(self, name, data):
        from django.core.files.uploadedfile import SimpleUploadedFile
        return self.client.post(self.dash, {"action": "upload", "file": SimpleUploadedFile(name, data)})

    def test_csv_upload_preview_then_add_and_email(self):
        from .models import Seller
        Seller.objects.create(fundraiser=self.f, first_name="Ava", last_initial="B", parent_email="b@example.com")
        csv_data = ("Student,Parent / Guardian,Email,Cell\n"
                    "Jake Sullivan,Erin Sullivan,erin@example.com,(574) 555-0101\n"
                    "\"Lopez, Maria\",Rosa,not-an-email,\n"
                    "Ava Brown,,b@example.com,\n"
                    ",,,\n"
                    "Theo,,theo@example.com,\n").encode()
        r = self._upload("roster.csv", csv_data)
        self.assertRedirects(r, reverse("web:seller_import", args=[self.f.token]))
        page = self.client.get(reverse("web:seller_import", args=[self.f.token]))
        self.assertContains(page, "3 sellers ready")
        self.assertContains(page, "already signed up")
        self.assertContains(page, "isn&#x27;t an email")
        self.assertContains(page, "Jake S.")
        self.assertNotContains(page, "Jake Sullivan")  # seller's last name never kept
        r = self.client.post(reverse("web:seller_import", args=[self.f.token]), {"email": "1"})
        self.assertRedirects(r, self.dash)
        names = sorted((s.first_name, s.last_initial, s.parent_email, s.parent_phone) for s in self.f.sellers.all())
        self.assertEqual(names, [("Ava", "B", "b@example.com", ""), ("Jake", "S", "erin@example.com", "574-555-0101"),
                                 ("Maria", "L", "", ""), ("Theo", "", "theo@example.com", "")])
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ["erin@example.com", "theo@example.com"])
        # posting the preview again doesn't add them twice
        self.client.post(reverse("web:seller_import", args=[self.f.token]), {"email": "1"})
        self.assertEqual(self.f.sellers.count(), 4)

    def test_excel_upload_from_the_template(self):
        import io
        from openpyxl import load_workbook
        r = self.client.get(reverse("web:import_template", args=[self.f.token]))
        wb = load_workbook(io.BytesIO(r.content))
        ws = wb.active
        ws.append(["Mia", "Jones", "Pat Jones", "pat@example.com", "5745550199", 25])
        buf = io.BytesIO()
        wb.save(buf)
        self._upload("Sellers.xlsx", buf.getvalue())
        self.client.post(reverse("web:seller_import", args=[self.f.token]), {})  # no email box ticked
        got = {s.first_name: s for s in self.f.sellers.all()}
        self.assertEqual(set(got), {"Jake", "Mia"})
        self.assertEqual((got["Mia"].goal, got["Mia"].last_initial, got["Mia"].parent_phone), (25, "J", "574-555-0199"))
        self.assertEqual(len(mail.outbox), 0)

    def test_bad_files_are_explained(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        r = self.client.post(self.dash, {"action": "upload", "file": SimpleUploadedFile("x.csv", b"Color,Size\nred,big\n")},
                             follow=True)
        self.assertContains(r, "couldn&#x27;t find a seller name column")
        r = self.client.post(self.dash, {"action": "upload", "file": SimpleUploadedFile("old.xls", b"\xd0\xcf\x11\xe0junk")},
                             follow=True)
        self.assertContains(r, "Save As")

    def test_group_message_goes_to_each_family_with_their_own_links(self):
        from .models import Seller
        a = Seller.objects.create(fundraiser=self.f, first_name="Jake", parent_email="amy@example.com")
        b = Seller.objects.create(fundraiser=self.f, first_name="Mia", parent_email="pat@example.com")
        Seller.objects.create(fundraiser=self.f, first_name="NoEmail")
        page = self.client.get(self.dash)
        self.assertContains(page, "Pickup reminder")
        self.assertContains(page, "Send to 2 families")
        self.client.post(self.dash, {"action": "message", "subject": "Pickup Friday", "message": "Bring a cooler."})
        by = {m.to[0]: m for m in mail.outbox}
        self.assertEqual(set(by), {"amy@example.com", "pat@example.com"})
        self.assertIn(reverse("web:order_page", args=[a.code]), by["amy@example.com"].body)
        self.assertNotIn(reverse("web:order_page", args=[b.code]), by["amy@example.com"].body)
        self.assertEqual(by["pat@example.com"].reply_to, ["kim@example.com"])
        self.assertContains(self.client.get(self.dash), '"Pickup Friday" to 2')

    def test_resend_one_link_and_coordinator_welcome(self):
        from .models import Seller
        s = Seller.objects.create(fundraiser=self.f, first_name="Jake", parent_email="amy@example.com")
        self.client.post(self.dash, {"action": "email_seller", "seller": s.pk})
        self.assertEqual(mail.outbox[-1].to, ["amy@example.com"])
        from . import emails
        e = emails.coordinator_welcome(self.f, "https://roundbellyspizza.com")
        self.assertEqual(e.status, "sent")
        self.assertIn(f"https://roundbellyspizza.com/group/{self.f.token}/", mail.outbox[-1].body)
        # the How-To Guide goes with it, and only with the coordinator's welcome
        self.assertEqual([a[0] for a in mail.outbox[-1].attachments], ["Raise-the-Dough-How-To-Guide.pdf"])
        self.assertTrue(mail.outbox[-1].attachments[0][1].startswith(b"%PDF"))
        self.assertEqual(mail.outbox[-2].attachments, [])

    def test_coordinator_changes_team_colors(self):
        self.client.post(self.dash, {"action": "colors", "color1": "#4B2E83", "color2": "#F6B400"})
        self.f.refresh_from_db()
        self.assertEqual((self.f.color1, self.f.color2), ("#4b2e83", "#f6b400"))
        r = self.client.post(self.dash, {"action": "colors", "color1": "red;}", "color2": "#000000"}, follow=True)
        self.assertContains(r, "Pick both colors")
        self.f.refresh_from_db()
        self.assertEqual(self.f.color1, "#4b2e83")

    def test_sample_flyer_before_any_sellers(self):
        from .models import Seller
        self.assertFalse(self.f.sellers.exists())
        r = self.client.get(reverse("web:sample_flyer", args=[self.f.token]))
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertFalse(Seller.objects.exists())  # the sample seller is never saved
        self.assertEqual(self.client.get(reverse("web:sample_flyer", args=["nope"])).status_code, 404)

    def test_demo_never_sends_but_logs(self):
        from .models import Seller
        self.f.is_demo = True
        self.f.save()
        Seller.objects.create(fundraiser=self.f, first_name="Jake", parent_email="amy@example.com")
        r = self.client.post(self.dash, {"action": "message", "subject": "Hi", "message": "Hello"}, follow=True)
        self.assertContains(r, "Nothing was sent")
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self.f.emails.get().status, "demo")

    @override_settings(EMAIL_BACKEND="web.tests.BrokenBackend")
    def test_failed_email_never_breaks_the_signup(self):
        r = self.client.post(reverse("web:join", args=[self.f.join_code]), {
            "first_name": "jake", "parent_name": "Amy", "parent_email": "amy@example.com", "goal": "10", "website": ""})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.f.emails.get().status, "failed")


from django.core.mail.backends.base import BaseEmailBackend  # noqa: E402


class BrokenBackend(BaseEmailBackend):
    def send_messages(self, messages):
        raise OSError("mail server down")


class FakeSquare:
    """Stands in for Square's API: payment links, orders and payments, kept in memory."""
    def __init__(self):
        self.links, self.orders, self.payments, self.calls = {}, {}, {}, []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path == "/v2/online-checkout/payment-links":
            n = len(self.links) + 1
            oid = f"ORDER{n}"
            total = sum(int(li["base_price_money"]["amount"]) * int(li["quantity"]) for li in body["order"]["line_items"])
            self.orders[oid] = {"id": oid, "total": total, "tenders": [], "body": body}
            self.links[f"LINK{n}"] = oid
            return {"payment_link": {"id": f"LINK{n}", "order_id": oid, "url": f"https://square.test/pay/{n}"}}
        if path.startswith("/v2/orders/"):
            o = self.orders[path.rsplit("/", 1)[1]]
            return {"order": {"id": o["id"], "tenders": [{"payment_id": p} for p in o["tenders"]]}}
        if path.startswith("/v2/payments/"):
            return {"payment": self.payments[path.rsplit("/", 1)[1]]}
        raise AssertionError(path)

    def pay(self, oid, cents=None, status="COMPLETED", location="LOC1"):
        pid = f"PAY{len(self.payments) + 1}"
        self.payments[pid] = {"id": pid, "status": status, "order_id": oid, "location_id": location,
                              "total_money": {"amount": cents if cents is not None else self.orders[oid]["total"]},
                              "card_details": {"card": {"card_brand": "VISA", "last_4": "4242"}},
                              "receipt_url": "https://squareup.test/receipt/x"}
        self.orders[oid]["tenders"].append(pid)
        return pid


@override_settings(SQUARE_ACCESS_TOKEN="tok", SQUARE_LOCATION_ID="LOC1", SQUARE_WEBHOOK_SIGNATURE_KEY="sig",
                   SQUARE_WEBHOOK_URL="https://roundbellyspizza.com/square/webhook/", SQUARE_CARD_FEE_PCT="3")
class SquareTest(TestCase):
    def setUp(self):
        from unittest import mock
        from .models import Fundraiser, Seller
        self.fake = FakeSquare()
        p = mock.patch("web.square.api", self.fake)
        p.start()
        self.addCleanup(p.stop)
        today = timezone.localdate()
        self.f = Fundraiser.objects.create(group="Test Tigers", coordinator="Coach", coordinator_email="c@example.com",
                                           sale_start=today, sale_end=today + timedelta(days=10), status="open")
        self.s = Seller.objects.create(fundraiser=self.f, first_name="Jake", parent_email="amy@example.com")

    def _card_order(self, **over):
        data = {"q_cheese_10": "2", "q_deluxe_gf": "1", "buyer_name": "Grandma", "buyer_email": "gma@example.com",
                "buyer_phone": "574-555-0101", "payment": "card", "website": ""}
        data.update(over)
        return self.client.post(reverse("web:order_page", args=[self.s.code]), data)

    def test_card_order_goes_to_square_and_only_counts_once_paid(self):
        from .models import Order, SquareCheckout
        r = self._card_order()
        self.assertRedirects(r, "https://square.test/pay/1", fetch_redirect_response=False)
        co = SquareCheckout.objects.get()
        self.assertEqual((co.amount, co.fee, co.status), (D("36"), D("0"), "open"))  # 2 x $10 + $16, group absorbs fee
        body = self.fake.calls[0][2]
        self.assertEqual(body["pre_populated_data"], {"buyer_email": "gma@example.com", "buyer_phone_number": "+15745550101"})
        self.assertIn(reverse("web:card_return", args=[self.s.code, co.token]), body["checkout_options"]["redirect_url"])
        self.assertEqual(Order.objects.count(), 0)          # nothing shows until Square says paid
        back = reverse("web:card_return", args=[self.s.code, co.token])
        self.assertContains(self.client.get(back), "checking with Square")
        self.fake.pay("ORDER1")
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.get(back)
        self.assertRedirects(r, reverse("web:order_thanks", args=[self.s.code]))
        o = Order.objects.get()
        self.assertEqual((o.payment, o.collected, o.total, o.pizzas, o.how), ("card", True, D("36"), 3, "online"))
        self.assertContains(self.client.get(reverse("web:order_thanks", args=[self.s.code])), "Paid by card")
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ["amy@example.com", "gma@example.com"])
        t = self.f.totals()
        self.assertEqual((t["card"], t["credit"]), (D("36"), D("34.92")))
        # coming back again (or the webhook) never makes a second order
        self.client.get(back)
        self.assertEqual(Order.objects.count(), 1)

    def test_short_or_wrong_payments_are_not_accepted(self):
        from .models import Order, SquareCheckout
        from . import square
        self._card_order()
        co = SquareCheckout.objects.get()
        self.fake.pay("ORDER1", cents=100)                         # paid less
        self.fake.pay("ORDER1", status="PENDING")                  # not finished
        self.fake.pay("ORDER1", location="OTHER")                  # another Square location
        self.assertFalse(square.confirm(co))
        self.assertEqual(Order.objects.count(), 0)

    def test_webhook_needs_a_valid_signature_and_records_the_payment(self):
        import base64, hashlib, hmac, json
        from .models import Order, SquareCheckout
        self._card_order()
        pid = self.fake.pay("ORDER1")
        body = json.dumps({"type": "payment.updated", "data": {"object": {"payment": {"id": pid, "order_id": "ORDER1"}}}})
        url = reverse("web:square_webhook")
        r = self.client.post(url, body, content_type="application/json", HTTP_X_SQUARE_HMACSHA256_SIGNATURE="nope")
        self.assertEqual(r.status_code, 403)
        sig = base64.b64encode(hmac.new(b"sig", ("https://roundbellyspizza.com/square/webhook/" + body).encode(),
                                        hashlib.sha256).digest()).decode()
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(url, body, content_type="application/json", HTTP_X_SQUARE_HMACSHA256_SIGNATURE=sig)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(SquareCheckout.objects.get().status, "paid")
        self.assertEqual(Order.objects.get().buyer_name, "Grandma")

    def test_square_down_offers_pay_later(self):
        from unittest import mock
        from . import square
        with mock.patch("web.square.api", side_effect=square.SquareError("Square said 500")):
            r = self._card_order()
        self.assertContains(r, "Card payment isn")
        self.assertContains(r, "Grandma")  # what they typed is kept

    @override_settings(SQUARE_ACCESS_TOKEN="")
    def test_no_card_choice_without_square(self):
        r = self.client.get(reverse("web:order_page", args=[self.s.code]))
        self.assertNotContains(r, "Pay by card now")
        r = self._card_order()
        self.assertEqual(r.status_code, 200)  # card isn't a valid choice

    def test_catering_deposit_link_paid_by_card(self):
        from .models import CateringRequest, PaymentRequest
        from django.contrib.auth.models import User
        cr = CateringRequest.objects.create(
            name="Pat Doe", email="pat@example.com", phone="574-555-0199", event_type="Graduation party",
            event_date=date(2027, 6, 12), start_time=time(17, 0), address="1 Main St", style="truck", guests=100,
            had_pizza="yes", venue_ok="yes", est_total=D("1500"), est_deposit=D("375"))
        admin_user = User.objects.create_superuser("office", "o@example.com", "pw")
        self.client.force_login(admin_user)
        r = self.client.post(reverse("admin:web_cateringrequest_changelist"),
                             {"action": "make_deposit_link", "_selected_action": [cr.pk]})
        pr = PaymentRequest.objects.get()
        self.assertRedirects(r, reverse("admin:web_paymentrequest_change", args=[pr.pk]))
        self.assertEqual((pr.amount, pr.email), (D("375"), "pat@example.com"))
        self.assertIn("graduation party on June 12, 2027", pr.description)
        r = self.client.post(reverse("admin:web_paymentrequest_change", args=[pr.pk]), {
            "status": "open", "name": pr.name, "email": pr.email, "description": pr.description, "amount": "400.00",
            "checkouts-TOTAL_FORMS": "0", "checkouts-INITIAL_FORMS": "0", "_email": "1"})
        self.assertRedirects(r, reverse("admin:web_paymentrequest_change", args=[pr.pk]))
        m = mail.outbox[-1]
        self.assertEqual(m.to, ["pat@example.com"])
        self.assertIn("$400.00", m.body)
        self.assertIn("$412.00", m.body)           # + 3% by card
        self.assertIn(reverse("web:pay", args=[pr.token]), m.body)
        self.client.logout()
        page = self.client.get(reverse("web:pay", args=[pr.token]))
        self.assertContains(page, "Pay $412.00 by card")
        self.assertContains(page, "Pay by check")
        r = self.client.post(reverse("web:pay", args=[pr.token]))
        self.assertRedirects(r, "https://square.test/pay/1", fetch_redirect_response=False)
        lines = self.fake.calls[0][2]["order"]["line_items"]
        self.assertEqual([li["base_price_money"]["amount"] for li in lines], [40000, 1200])
        co = pr.checkouts.get()
        self.fake.pay(co.square_order_id)
        with self.captureOnCommitCallbacks(execute=True):
            page = self.client.get(reverse("web:pay_done", args=[pr.token, co.token]))
        self.assertContains(page, "Paid. Thank you!")
        pr.refresh_from_db()
        cr.refresh_from_db()
        self.assertEqual((pr.status, pr.paid_total), ("paid", D("412.00")))
        self.assertIn("paid online, $412.00 (Visa ending 4242)", cr.office_notes)
        to = sorted(m.to[0] for m in mail.outbox[-2:])
        self.assertEqual(to, ["adam@roundbellyspizza.com", "pat@example.com"])
        # a paid link can't be paid again
        self.client.post(reverse("web:pay", args=[pr.token]))
        self.assertEqual(pr.checkouts.count(), 1)


def _png(w=1200, h=800, mode="RGBA"):
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new(mode, (w, h), (200, 30, 30, 255) if mode == "RGBA" else (200, 30, 30)).save(buf, "PNG")
    return buf.getvalue()


class PictureTest(TestCase):
    def setUp(self):
        from .models import Fundraiser, Seller
        today = timezone.localdate()
        self.f = Fundraiser.objects.create(group="Test Tigers", coordinator="Coach", coordinator_email="c@example.com",
                                           sale_start=today, sale_end=today + timedelta(days=10), status="open")
        self.s = Seller.objects.create(fundraiser=self.f, first_name="Jake")
        self.dash = reverse("web:coordinator", args=[self.f.token])

    def test_coordinator_adds_logo_it_shows_everywhere_then_removes_it(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .models import Picture
        self.client.post(self.dash, {"action": "logo", "logo": SimpleUploadedFile("logo.png", _png(3000, 1500))})
        self.f.refresh_from_db()
        pic = Picture.objects.get()
        self.assertEqual((self.f.logo_id, pic.width, pic.height, pic.content_type), (pic.pk, 800, 400, "image/png"))
        src = reverse("web:picture", args=[pic.pk])
        for url in [reverse("web:order_page", args=[self.s.code]), reverse("web:join", args=[self.f.join_code]),
                    reverse("web:seller_home", args=[self.s.token]), self.dash]:
            self.assertContains(self.client.get(url), src)
        r = self.client.get(src)
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "image/png"))
        self.assertIn("immutable", r["Cache-Control"])
        pdf = self.client.get(reverse("web:seller_flyer", args=[self.s.token]))
        self.assertEqual(pdf.status_code, 200)
        # a new logo replaces the old one (old picture deleted)
        self.client.post(self.dash, {"action": "logo", "logo": SimpleUploadedFile("l2.png", _png(300, 300))})
        self.assertEqual(Picture.objects.count(), 1)
        self.client.post(self.dash, {"action": "logo_off"})
        self.f.refresh_from_db()
        self.assertEqual((self.f.logo_id, Picture.objects.count()), (None, 0))
        self.assertEqual(self.client.get(src).status_code, 404)

    def test_not_a_picture_is_refused_politely(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        r = self.client.post(self.dash, {"action": "logo", "logo": SimpleUploadedFile("x.png", b"<svg>hi</svg>")},
                             follow=True)
        self.assertContains(r, "couldn&#x27;t open that picture")
        self.f.refresh_from_db()
        self.assertIsNone(self.f.logo_id)

    def test_office_adds_event_photo(self):
        from django.contrib.auth.models import User
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .models import Booking, Picture
        self.client.force_login(User.objects.create_superuser("office", "o@example.com", "pw"))
        day = timezone.localdate() + timedelta(days=5)
        data = {"kind": "public", "title": "Fall Fest", "date": day.isoformat(), "start_time": "11:00",
                "end_time": "15:00", "venue": "", "address": "1 Main St, Mishawaka", "description": "Come hungry",
                "link": "", "notes": "", "from_request": ""}
        r = self.client.post(reverse("admin:web_booking_add"), {**data, "upload": SimpleUploadedFile("p.jpg", _png(4000, 3000, "RGB"))})
        self.assertEqual(r.status_code, 302)
        b = Booking.objects.get()
        pic = Picture.objects.get()
        self.assertEqual((b.photo_id, pic.content_type, pic.width), (pic.pk, "image/jpeg", 1600))
        self.assertContains(self.client.get(reverse("web:events")), reverse("web:picture", args=[pic.pk]))
        r = self.client.post(reverse("admin:web_booking_change", args=[b.pk]), {**data, "remove_picture": "on"})
        b.refresh_from_db()
        self.assertEqual((b.photo_id, Picture.objects.count()), (None, 0))


@override_settings(SQUARE_ACCESS_TOKEN="tok", SQUARE_LOCATION_ID="LOC1")
class WholesaleTest(TestCase):
    def setUp(self):
        from unittest import mock
        from django.contrib.auth.models import User
        from .models import WholesaleCustomer, WholesalePrice
        self.fake = FakeSquare()
        p = mock.patch("web.square.api", self.fake)
        p.start()
        self.addCleanup(p.stop)
        self.office = User.objects.create_superuser("office", "o@example.com", "pw")
        self.c = WholesaleCustomer.objects.create(business="Corner Market", contact="Sam", email="Sam@CornerMarket.com",
                                                  phone="574-555-0150", address="9 Elm St")
        WholesalePrice.objects.create(customer=self.c, flavor="deluxe", size="12", price=D("7.50"))

    def _invite_and_set_password(self):
        import re
        self.client.force_login(self.office)
        self.client.post(reverse("admin:web_wholesalecustomer_changelist"),
                         {"action": "invite_stores", "_selected_action": [self.c.pk]})
        self.client.logout()
        m = mail.outbox[-1]
        self.assertEqual(m.to, ["sam@cornermarket.com"])
        link = re.search(r"https?://\S+/wholesale/set-password/\S+/", m.body).group(0)
        path = link.split("testserver", 1)[1]
        r = self.client.get(path, follow=True)                 # Django swaps the token for a session link
        self.assertContains(r, "Save my password")
        r = self.client.post(r.redirect_chain[-1][0], {"new_password1": "Pizza-Freezer-27", "new_password2": "Pizza-Freezer-27"})
        self.assertRedirects(r, reverse("web:ws_login"))
        return link

    def _login(self):
        return self.client.post(reverse("web:ws_login"), {"username": "sam@cornermarket.com", "password": "Pizza-Freezer-27"})

    def test_invite_set_password_log_in_and_order_pay_on_delivery(self):
        from .models import WholesaleOrder
        self._invite_and_set_password()
        self.c.refresh_from_db()
        self.assertTrue(self.c.user and not self.c.user.is_staff)
        self.assertRedirects(self._login(), reverse("web:ws_order"))
        page = self.client.get(reverse("web:ws_order"))
        self.assertContains(page, "$5")          # standard cheese 10"
        self.assertContains(page, "$7.50")       # their own deluxe 12" price
        self.assertNotContains(page, "$13")      # never fundraiser prices
        r = self.client.post(reverse("web:ws_order"), {"q_cheese_10": "8", "q_deluxe_12": "3", "payment": "delivery"})
        self.assertContains(r, "minimum order is 12 pizzas. You have 11")
        self.assertEqual(WholesaleOrder.objects.count(), 0)
        mail.outbox.clear()
        r = self.client.post(reverse("web:ws_order"), {"q_cheese_10": "9", "q_deluxe_12": "3", "payment": "delivery",
                                                       "note": "Back door"})
        o = WholesaleOrder.objects.get()
        self.assertRedirects(r, reverse("web:ws_order_detail", args=[o.pk]))
        self.assertEqual((o.pizzas, o.total, o.payment, o.paid, o.status), (12, D("67.50"), "delivery", False, "new"))
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ["adam@roundbellyspizza.com", "sam@cornermarket.com"])
        self.assertIn(o.number, mail.outbox[0].subject + mail.outbox[1].subject)
        # reorder prefills the last order
        self.assertContains(self.client.get(reverse("web:ws_order") + f"?reorder={o.pk}"), 'value="9"')

    def test_card_order_only_exists_once_paid(self):
        from .models import SquareCheckout, WholesaleOrder
        self._invite_and_set_password()
        self._login()
        r = self.client.post(reverse("web:ws_order"), {"q_pepperoni_gf": "12", "payment": "card"})
        self.assertRedirects(r, "https://square.test/pay/1", fetch_redirect_response=False)
        co = SquareCheckout.objects.get()
        self.assertEqual((co.kind, co.amount, co.fee), ("wholesale", D("84"), D("0")))   # 12 x $7, no card fee
        self.assertEqual(WholesaleOrder.objects.count(), 0)
        self.fake.pay(co.square_order_id)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.get(reverse("web:ws_paid", args=[co.token]))
        o = WholesaleOrder.objects.get()
        self.assertRedirects(r, reverse("web:ws_order_detail", args=[o.pk]))
        self.assertEqual((o.payment, o.paid, o.total), ("card", True, D("84")))

    def test_stores_only_see_their_own_orders_and_never_the_office(self):
        from django.contrib.auth.models import User
        from .models import WholesaleCustomer
        from . import square as sq
        other = WholesaleCustomer.objects.create(business="Gas N Go", email="g@example.com")
        theirs = sq.make_wholesale_order(other, [("cheese", "10", 12, D("5"))], "delivery", None, "")
        self._invite_and_set_password()
        self._login()
        self.assertEqual(self.client.get(reverse("web:ws_order_detail", args=[theirs.pk])).status_code, 404)
        self.assertNotEqual(self.client.get("/office/").status_code, 200)
        # an office login can't use the store pages, a turned-off store can't log in
        self.client.logout()
        self.client.force_login(self.office)
        self.assertRedirects(self.client.get(reverse("web:ws_order")),
                             f"{reverse('web:ws_login')}?next={reverse('web:ws_order')}", fetch_redirect_response=False)
        self.client.logout()
        self.c.active = False
        self.c.save()
        r = self._login()
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "isn&#x27;t set up for wholesale")

    def test_forgot_password_never_says_who_has_an_account(self):
        self._invite_and_set_password()
        mail.outbox.clear()
        for email in ["sam@cornermarket.com", "nobody@example.com"]:
            r = self.client.post(reverse("web:ws_forgot"), {"email": email}, follow=True)
            self.assertContains(r, "If that email has a wholesale login")
        self.assertEqual([m.to for m in mail.outbox], [["sam@cornermarket.com"]])

    def test_minimum_and_price_tampering(self):
        from .models import WholesaleOrder
        self._invite_and_set_password()
        self._login()
        # posted prices are ignored; only quantities count
        self.client.post(reverse("web:ws_order"), {"q_cheese_10": "12", "price_cheese_10": "0.01", "payment": "delivery"})
        self.assertEqual(WholesaleOrder.objects.get().total, D("60"))


@override_settings(SQUARE_ACCESS_TOKEN="tok", SQUARE_LOCATION_ID="LOC1", SQUARE_CARD_FEE_PCT="3")
class QuoteTest(TestCase):
    def setUp(self):
        from unittest import mock
        from django.contrib.auth.models import User
        from .models import CateringRequest
        self.fake = FakeSquare()
        p = mock.patch("web.square.api", self.fake)
        p.start()
        self.addCleanup(p.stop)
        self.office = User.objects.create_superuser("office", "o@example.com", "pw")
        self.day = timezone.localdate() + timedelta(days=60)
        self.cr = CateringRequest.objects.create(
            name="Jordan Lee", email="jordan@example.com", phone="574-555-0177", event_type="Rehearsal dinner",
            event_date=self.day, start_time=time(18, 0), venue="Lee Farm", address="5 Barn Rd, Granger", style="buffet",
            guests=60, addons=["salad"], extra_hours=1, had_pizza="yes", venue_ok="yes",
            est_total=D("1820"), est_deposit=D("455"))

    def _make_quote(self):
        from .models import CateringQuote
        self.client.force_login(self.office)
        r = self.client.post(reverse("admin:web_cateringrequest_changelist"),
                             {"action": "make_quote", "_selected_action": [self.cr.pk]})
        q = CateringQuote.objects.get()
        self.assertRedirects(r, reverse("admin:web_cateringquote_change", args=[q.pk]))
        return q

    def test_quote_lines_come_from_the_price_rules(self):
        q = self._make_quote()
        got = [(l.description, l.qty, l.unit_price) for l in q.lines.all()]
        self.assertEqual(got, [("Buffet Style pizza (3-hour service)", D("60"), D("20")),
                               ("Salad bar", D("60"), D("7")),
                               ("Event minimum (Buffet Style, $2,000)", D("1"), D("380")),
                               ("Extra service time (per hour)", D("1"), D("200"))])
        self.assertEqual((q.subtotal, q.tax, q.total, q.deposit), (D("2200.00"), D("154.00"), D("2354.00"), D("588.50")))
        self.assertEqual(q.balance_due, self.day - timedelta(days=7))

    def test_email_approve_pay_deposit_books_date_then_balance(self):
        from .models import Booking, CateringQuote, CateringRequest, PaymentRequest
        from . import quotes
        q = self._make_quote()
        page = reverse("web:quote", args=[q.token])
        self.client.logout()
        self.assertEqual(self.client.get(page).status_code, 404)            # drafts aren't shown
        self.client.force_login(self.office)
        # office adds a discount line and emails it
        url = reverse("admin:web_cateringquote_change", args=[q.pk])
        form = self.client.get(url).context["adminform"].form
        data = {k: v for k, v in form.initial.items() if v is not None and k not in ("addons", "rebuild")}
        data.update({"status": "draft", "event_date": self.day.isoformat(), "start_time": "18:00", "addons": ["salad"],
                     "valid_until": (timezone.localdate() + timedelta(days=14)).isoformat(), "_email": "1",
                     "message": "Thanks for thinking of us!", "catering": ""})
        lines = list(q.lines.all())
        data.update({"lines-TOTAL_FORMS": str(len(lines) + 1), "lines-INITIAL_FORMS": str(len(lines)),
                     "lines-MIN_NUM_FORMS": "0", "lines-MAX_NUM_FORMS": "1000"})
        dets = list(q.details.all())
        data.update({"details-TOTAL_FORMS": str(len(dets)), "details-INITIAL_FORMS": str(len(dets)),
                     "details-MIN_NUM_FORMS": "0", "details-MAX_NUM_FORMS": "1000"})
        for i, d in enumerate(dets):
            data.update({f"details-{i}-id": d.pk, f"details-{i}-quote": q.pk, f"details-{i}-label": d.label,
                         f"details-{i}-value": "Navy" if d.label == "Napkin color" else "", f"details-{i}-sort": i})
        for i, l in enumerate(lines):
            data.update({f"lines-{i}-id": l.pk, f"lines-{i}-quote": q.pk, f"lines-{i}-description": l.description,
                         f"lines-{i}-qty": str(l.qty), f"lines-{i}-unit_price": str(l.unit_price), f"lines-{i}-sort": i})
        n = len(lines)
        data.update({f"lines-{n}-quote": q.pk, f"lines-{n}-description": "Friends & family discount",
                     f"lines-{n}-qty": "1", f"lines-{n}-unit_price": "-200", f"lines-{n}-sort": "9"})
        r = self.client.post(url, data)
        self.assertRedirects(r, url)
        q.refresh_from_db()
        self.assertEqual((q.status, q.subtotal, q.total), ("sent", D("2000.00"), D("2140.00")))
        m = mail.outbox[-1]
        self.assertEqual(m.to, ["jordan@example.com"])
        self.assertIn(page, m.body)
        self.assertIn("Thanks for thinking of us!", m.body)
        self.cr.refresh_from_db()
        self.assertEqual(self.cr.status, CateringRequest.QUOTED)
        # customer approves -> straight to the deposit pay page
        self.client.logout()
        self.assertContains(self.client.get(page), "Approve and pay deposit")
        r = self.client.post(page, {"typed_name": "Jordan Lee"})               # forgot the tick box
        self.assertContains(r, "tick the box")
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(page, {"typed_name": "Jordan Lee", "agree": "on"})
        q.refresh_from_db()
        pr = q.deposit_request
        self.assertRedirects(r, reverse("web:pay", args=[pr.token]))
        self.assertEqual((q.status, pr.amount, pr.catering_id), ("approved", D("535.00"), self.cr.pk))
        self.assertIn("approved", mail.outbox[-1].subject)                      # office alert
        self.assertEqual(Booking.objects.count(), 0)                            # not booked until the deposit is paid
        # pays the deposit by card (3% fee on top)
        self.client.post(reverse("web:pay", args=[pr.token]))
        co = pr.checkouts.get()
        self.assertEqual(co.amount + co.fee, D("551.05"))
        self.fake.pay(co.square_order_id)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.get(reverse("web:pay_done", args=[pr.token, co.token]))
        b = Booking.objects.get()
        self.assertEqual((b.kind, b.date, b.from_request_id), ("private", self.day, self.cr.pk))
        self.cr.refresh_from_db()
        self.assertEqual(self.cr.status, CateringRequest.BOOKED)
        self.assertContains(self.client.get(page), "is booked")
        # balance goes out by itself only once it's due
        self.assertEqual(quotes.send_due_balances("https://roundbellyspizza.com"), 0)
        CateringQuote.objects.filter(pk=q.pk).update(event_date=timezone.localdate() + timedelta(days=7))
        mail.outbox.clear()
        self.assertEqual(quotes.send_due_balances("https://roundbellyspizza.com"), 1)
        q.refresh_from_db()
        self.assertEqual(q.balance_request.amount, D("1605.00"))               # total - deposit (fee not counted)
        self.assertEqual(mail.outbox[0].to, ["jordan@example.com"])
        self.assertIn("Balance for your rehearsal dinner", mail.outbox[0].body)
        self.assertEqual(quotes.send_due_balances("https://roundbellyspizza.com"), 0)   # never twice

    def test_deposit_by_check_and_expired_quote(self):
        from .models import Booking, CateringQuote
        from . import quotes
        q = self._make_quote()
        CateringQuote.objects.filter(pk=q.pk).update(status="sent", valid_until=timezone.localdate() - timedelta(days=1))
        self.client.logout()
        page = reverse("web:quote", args=[q.token])
        self.assertContains(self.client.get(page), "expired")
        self.client.post(page, {"typed_name": "Jordan", "agree": "on"})
        q.refresh_from_db()
        self.assertEqual(q.status, "sent")
        CateringQuote.objects.filter(pk=q.pk).update(valid_until=timezone.localdate() + timedelta(days=3))
        self.client.post(page, {"typed_name": "Jordan", "agree": "on"})
        q.refresh_from_db()
        self.client.force_login(self.office)
        self.client.post(reverse("admin:web_cateringquote_changelist"),
                         {"action": "quote_deposit_check", "_selected_action": [q.pk]})
        q.refresh_from_db()
        self.assertTrue(q.deposit_paid)
        self.assertEqual(Booking.objects.count(), 1)

    def test_office_can_write_a_quote_from_scratch(self):
        from .models import CateringQuote
        self.client.force_login(self.office)
        r = self.client.post(reverse("admin:web_cateringquote_add"), {
            "status": "draft", "name": "Phone Caller", "email": "caller@example.com", "event_type": "Birthday",
            "event_date": self.day.isoformat(), "start_time": "12:00", "style": "truck", "guests": "120",
            "extra_hours": "0", "tax_pct": "6", "valid_until": (timezone.localdate() + timedelta(days=14)).isoformat(),
            "lines-TOTAL_FORMS": "0", "lines-INITIAL_FORMS": "0", "lines-MIN_NUM_FORMS": "0", "lines-MAX_NUM_FORMS": "1000",
            "details-TOTAL_FORMS": "0", "details-INITIAL_FORMS": "0", "details-MIN_NUM_FORMS": "0",
            "details-MAX_NUM_FORMS": "1000"})
        self.assertEqual(r.status_code, 302)
        q = CateringQuote.objects.get()
        self.assertIn("Napkin color", [d.label for d in q.details.all()])   # standard rows added for hand-made quotes
        self.assertEqual((q.subtotal, q.tax, q.total), (D("1800.00"), D("108.00"), D("1908.00")))  # 120 x $15, 6% MI tax


    def test_event_details_rows_sheet_and_customer_view(self):
        from .models import CateringQuote, QuoteDetail
        q = self._make_quote()
        labels = [d.label for d in q.details.all()]
        self.assertEqual(labels, ["Pizza choices (5)", "Napkin color", "Plate color", "Plasticware color",
                                  "Salad dressings", "Day-of contact (name + phone)"])   # buffet + salad bar
        QuoteDetail.objects.filter(quote=q, label="Napkin color").update(value="Navy")
        QuoteDetail.objects.create(quote=q, label="Donut sprinkles", value="Gold and white", sort=20)
        CateringQuote.objects.filter(pk=q.pk).update(crew_notes="Park by the red barn. Nut allergy at table 3.",
                                                     status="sent")
        sheet = self.client.get(reverse("admin:web_cateringquote_sheet", args=[q.pk]))
        for text in ["Navy", "Gold and white", "Park by the red barn", "Lee Farm", "Not approved yet"]:
            self.assertContains(sheet, text)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("admin:web_cateringquote_sheet", args=[q.pk])).status_code, 302)
        page = self.client.get(reverse("web:quote", args=[q.token]))
        self.assertContains(page, "Your event details")
        self.assertContains(page, "Gold and white")
        self.assertNotContains(page, "red barn")               # crew notes never shown to the customer
        self.assertNotContains(page, "Plate color")            # empty rows are left off
        CateringQuote.objects.filter(pk=q.pk).update(show_details=False)
        self.assertNotContains(self.client.get(reverse("web:quote", args=[q.token])), "Your event details")


class ShareImageTest(TestCase):
    def test_default_and_uploaded_share_picture(self):
        import io
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from . import pictures
        from .models import SiteSettings
        r = self.client.get(reverse("web:home"))
        self.assertContains(r, "web/img/share")
        buf = io.BytesIO()
        Image.new("RGB", (900, 900), "red").save(buf, "JPEG")
        site = SiteSettings.get()
        site.share_image = pictures.prepare(SimpleUploadedFile("x.jpg", buf.getvalue()), "share")
        site.save()
        self.assertEqual((site.share_image.width, site.share_image.height), (1200, 630))
        self.assertContains(self.client.get(reverse("web:home")), site.share_image.url)


class StoreSignsTest(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User
        from .models import WholesaleCustomer
        self.office = User.objects.create_superuser("office", "o@example.com", "pw")
        self.c = WholesaleCustomer.objects.create(business="Corner Market", email="sam@cornermarket.com")
        self.other = WholesaleCustomer.objects.create(business="Other Store", email="x@other.com")
        from .wholesale import ensure_user
        u = ensure_user(self.c)
        u.set_password("Pizza-Freezer-27"); u.save()

    def test_new_stores_carry_everything_and_every_sign_renders(self):
        from . import content, store_signs
        flavors, sizes = store_signs.carried(self.c)
        self.assertEqual(len(flavors), len(content.FLAVORS))
        self.assertEqual(sizes, ["10", "12", "gf"])
        for kind in store_signs.KINDS:
            data, ctype, _ = store_signs.make(kind, self.c)
            self.assertTrue(data.startswith(b"%PDF") if ctype == "application/pdf" else data[:2] == b"\xff\xd8")

    def test_office_picks_flavors_and_the_signs_follow(self):
        from . import store_signs
        self.client.force_login(self.office)
        url = reverse("admin:web_wholesalecustomer_change", args=[self.c.pk])
        r = self.client.get(url)
        self.assertContains(r, "Flavors they carry")
        self.assertContains(r, reverse("admin:web_wholesalecustomer_sign", args=[self.c.pk, "poster"]))
        data = {"business": "Corner Market", "contact": "", "email": "sam@cornermarket.com", "phone": "", "address": "",
                "delivery_notes": "", "active": "on", "office_notes": "", "carries_flavors": ["pepperoni", "deluxe"],
                "carries_sizes": ["12"], "prices-TOTAL_FORMS": "0", "prices-INITIAL_FORMS": "0",
                "prices-MIN_NUM_FORMS": "0", "prices-MAX_NUM_FORMS": "1000"}
        r = self.client.post(url, data)
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["adminform"].form.errors)
        self.c.refresh_from_db()
        self.assertEqual(self.c.carries_flavors, ["pepperoni", "deluxe"])
        flavors, sizes = store_signs.carried(self.c)
        self.assertEqual([f["slug"] for f in flavors], ["pepperoni", "deluxe"])
        self.assertEqual(sizes, ["12"])
        r = self.client.get(reverse("admin:web_wholesalecustomer_sign", args=[self.c.pk, "cling"]))
        self.assertEqual(r["Content-Type"], "application/pdf")

    def test_store_prints_its_own_signs_and_can_change_what_it_carries(self):
        self.assertEqual(self.client.get(reverse("web:ws_signs")).status_code, 302)   # login first
        self.client.post(reverse("web:ws_login"), {"username": "sam@cornermarket.com", "password": "Pizza-Freezer-27"})
        r = self.client.get(reverse("web:ws_signs"))
        self.assertContains(r, "Window cling")
        r = self.client.post(reverse("web:ws_signs"), {"carries_flavors": ["cheese"], "carries_sizes": ["10", "gf"]})
        self.assertRedirects(r, reverse("web:ws_signs"))
        self.c.refresh_from_db()
        self.assertEqual(self.c.carries_flavors, ["cheese"])
        r = self.client.post(reverse("web:ws_signs"), {"carries_flavors": [], "carries_sizes": ["10"]})
        self.assertContains(r, "Pick at least one flavor")
        r = self.client.get(reverse("web:ws_sign_file", args=["poster"]) + "?download=1")
        self.assertIn("attachment", r["Content-Disposition"])
        self.assertEqual(self.client.get(reverse("web:ws_sign_file", args=["nope"])).status_code, 404)
        self.other.refresh_from_db()
        self.assertEqual(len(self.other.carries_flavors), 7)      # untouched


class SignProofsEmailTest(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User
        from .models import WholesaleCustomer
        self.office = User.objects.create_superuser("office2", "o2@example.com", "pw")
        self.c = WholesaleCustomer.objects.create(business="Corner Market", contact="Sam", email="sam@cornermarket.com",
                                                  carries_flavors=["pepperoni", "deluxe"], carries_sizes=["12"])

    def test_office_emails_the_proofs_with_the_signs_attached(self):
        from django.core import mail
        from .models import EmailLog
        self.client.force_login(self.office)
        url = reverse("admin:web_wholesalecustomer_signs_email", args=[self.c.pk])
        r = self.client.get(url)
        self.assertContains(r, "Pepperoni, Deluxe")
        self.assertContains(r, "Thanks for carrying")
        r = self.client.post(url, {"to": "buyer@cornermarket.com", "note": "Here you go, Sam!",
                                   "kinds": ["poster", "door", "social"]})
        self.assertRedirects(r, reverse("admin:web_wholesalecustomer_change", args=[self.c.pk]))
        self.assertEqual(len(mail.outbox), 1)
        m = mail.outbox[0]
        self.assertEqual(m.to, ["buyer@cornermarket.com"])
        self.assertIn("Here you go, Sam!", m.body)
        self.assertIn("Pepperoni, Deluxe", m.body)
        names = [a[0] for a in m.attachments]
        self.assertEqual(names, ["Roundbellys-poster.pdf", "Roundbellys-freezer-door-sticker.pdf",
                                 "Roundbellys-social-post.jpg"])
        self.assertEqual(EmailLog.objects.get().kind, "ws_signs")

    def test_list_action_opens_the_page_for_one_store(self):
        self.client.force_login(self.office)
        r = self.client.post(reverse("admin:web_wholesalecustomer_changelist"),
                             {"action": "email_sign_proofs", "_selected_action": [self.c.pk]})
        self.assertRedirects(r, reverse("admin:web_wholesalecustomer_signs_email", args=[self.c.pk]))

    def test_needs_an_office_login(self):
        r = self.client.get(reverse("admin:web_wholesalecustomer_signs_email", args=[self.c.pk]))
        self.assertEqual(r.status_code, 302)
