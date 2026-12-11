# roundbellyspizza.com - project notes for Claude

Public website for **Roundbelly's Pizza** (owner Adam, adam@roundbellyspizza.com), replacing the old Wix site.
Roundbelly's = wood-fired **Pizza Bus** catering (red Blue Bird school bus with a wood-burning oven, "Wood Fire Pizza"
on the side) + public cooks ("events") + frozen take-and-bake pizzas for **fundraisers** and **wholesale**, made in
its own USDA-inspected kitchen in South Bend, IN. Revenue today: ~50% private catering, ~30% events, ~20%
wholesale + fundraising; Adam's goal is to grow so catering and wholesale/fundraising are ~50/50.

## Working with Adam
- Plain language, no jargon; he isn't a programmer. Deploy / setup steps go in the chat reply, never in a file.
- **This repo: Claude may commit and push directly** (Adam, Nov 22 2026). Render deploys on push.
- **Never change the ch-erp repo from this project** (Adam has other work going on there). Read it only.
- Phone first: most visitors are on phones.

## Stack (same as the ERP on purpose)
Django 5.2, Postgres on Render (sqlite locally), whitenoise, gunicorn. Server-rendered templates + one small vanilla
JS file (`web/static/web/js/estimate.js`). No frontend framework. Uploaded files would have to live in the DB
(Render's disk is wiped on deploy): `Picture` model (web/pictures.py: Pillow re-saves every upload, turns phone
photos upright, drops camera data, shrinks - photos JPEG 1600 px, logos PNG 800 px keeping transparency; served
at /img/<pk>/ cached forever, a new upload = a new Picture). Used by Booking.photo (office Bookings & events form:
upload / remove, shows on the event card) and Fundraiser.logo (coordinator dashboard "Your team logo" or office
Fundraisers form; shows on order / join / seller / dashboard / import headers on a white tile, and at the top of
the flyer's right panel - the panel tightens up, long team names cut to 2 lines). Site photos are static files. Videos (Dec 9 2026): web/static/web/video/raise-the-dough-fast-cut.mp4 (Fundraising page, under How it works) and raise-the-dough-walkthrough.mp4 (coordinator dashboard, <details> box, open while the group has no sellers); faststart H.264, poster jpgs; whitenoise serves Range requests. Sources + scripts in the chat's /home/claude/vid (compose.py, hype.py); music = Adam's chosen track, no voiceover (he rejected the computer voices).

Run locally: `NO_WHITENOISE=1 python3 manage.py runserver` / tests: `NO_WHITENOISE=1 TESTING=1 python3 manage.py test web`.
`build.sh` (Render) = install, collectstatic, migrate, `setup_site` (settings row + first office login from
ADMIN_USERNAME / ADMIN_PASSWORD env vars). `render.yaml` = web service `roundbellys-site` + Postgres `roundbellys-site-db`.

## Layout
- `web/pricing.py` - THE catering price rules (Food Truck $15/guest, 2 h, $1,500 min; Buffet $20/guest, 5 pizzas,
  3 h, $2,000 min; add-ons breadsticks $5, salad bar $7, mini donuts $7, cheesecake bar $10 per guest; minimum is on
  the TOTAL incl. add-ons; $200/extra hour; 25% deposit, balance 7 days before; plus tax; 3% fee on credit cards only).
  `as_json()` feeds the page estimator; every request is re-priced on the server.
- `web/content.py` - flavors + ingredients + fundraiser prices (Classics 10/12/13, Specialties 12/14/15,
  The Works 13/15/16 for 10" / 12" / GF 12"); team keeps 40%.
- `web/models.py` - SiteSettings (program name "Raise the Dough" - a setting, NEVER in URLs/QR codes; phone, email,
  tasting place/days, service area), Booking (public event = shown on site / private catering = only blocks the
  date), CateringRequest, FundraiserInquiry, ContactMessage.
- Office = Django admin at `/office/` ("Roundbelly's office"). Catering requests have a "Book these dates" action.
- Forms: honeypot field `website` (bots dropped silently), phone normalised to 574-555-1234, office alert email via
  SMTP env vars (EMAIL_HOST etc.); without them it logs to the console (request is saved either way).
- Old Wix paths /shop and /wholesale-shop redirect.
- Link previews (og:image, Dec 10 2026): SiteSettings.share_image (office Site settings upload, pictures kind "share" = cropped to 1200x630); blank = static web/img/share.jpg (Bus in the trees + logo band, made from img/photos/bus-trees.webp). Adam also liked an oven-glow version (bus-trees/oven-glow both fine).

## Fundraising reward (Adam, Nov 22 2026)
NOT every group: only when a club/group's sale is big enough to make it make sense, Roundbelly's sets a party goal;
hitting it = the Pizza Bus comes and throws a pizza party (wood-fired on site). Site copy says "bigger sales can earn".
Done every year at e.g. - Middlebury Elementary is on year 3 (party Nov 2026); principal Marion Hostetler wrote a
thank-you letter (Nov 18 2024; "best day ever", each student + staff got their own 10" pizza). It's the headline of the
Fundraising page. Exact terms (goal amount, who qualifies) still to confirm with Adam. Testimonials model: quotes only
show once "show" is ticked (permission first); Middlebury quote loaded hidden by migration 0003.

## Design
Colors from the Bus: bus red #a3281c, school-bus yellow #f6b400, ember #ff7a1a, ink #1b1714, soot #241a15. Fonts:
Archivo Black (display) + Bitter (body), self-hosted woff2 (OFL). The one bold element = the "order ticket" price
estimator (torn-paper top, tilted, hard yellow shadow). Buttons have hard offset shadows like sign lettering.
Tagline "Never trust a skinny chef." (from the frozen-pizza fundraising label, `img/fundraising-badge.webp`).
Navy & Gold is a FLYER option for team colors, not the site's look.
Photos: `img/photos/` from Roundbelly's Facebook (Bus, oven, food). team-bus = a local high school team at the Bus
(the school posted it to Roundbelly's page itself; used on Fundraising, school not named). School-class photo (sent by
a school after its fundraiser, with a thank-you card) is only 320 px - need a bigger copy. Toddler-with-mini-donuts
photo NOT used until Adam confirms the parents' OK.

## Plan (stages)
1. DONE (Nov 22 2026): public site - home, catering + instant estimate + request form, events, our pizza,
   fundraising info + application, wholesale, about, contact; office admin.
2. Catering behind the scenes: deposit pay links DONE (Nov 28, see Square below). QUOTES DONE (Dec 8 2026),
   `web/quotes.py`: `CateringQuote` (Q1000+pk; customer + event fields, style/guests/addons/extra_hours, personal
   note, tax_pct (default SiteSettings.catering_tax_pct = 7, per quote e.g. MI 6), valid_until (SiteSettings
   quote_valid_days 14), stored subtotal/tax/total/deposit (25% of total incl. tax) via recalc) + `QuoteLine`
   (description, qty, unit_price - negative = discount). Office: Catering requests action "Make a quote" (lines
   from pricing.estimate: style x guests, each add-on x guests, minimum adjustment, extra hours) -> edit lines /
   "Rebuild the price lines" box -> "Save and email the quote" (status sent, request -> Quote sent). Customer page
   /quote/<token>/ (drafts 404; expired after valid_until; terms list) -> typed name + agree box -> "Approve and pay
   deposit" -> deposit PaymentRequest (once) -> /pay/<token>/; office alert email. Deposit paid (Square, or quote
   action "Deposit paid by check") -> `book_event`: private Booking blocks the date, request -> Booked
   (`quotes.on_payment` called from square._record). Balance (total - deposit amount) pay link emailed by
   `send_due_balances` from 7 days before the event: `DailyKick` middleware (first visit of the day per worker,
   background thread; off in tests), `manage.py send_balance_links`, or quote action "Send the balance pay link now".
   Approved quotes' lines are locked. Event details (Dec 9 2026): `QuoteDetail` rows (label / value, always
   editable) - `quotes.default_details` adds blank rows when a quote is made (Pizza choices (5) for buffet, Napkin /
   Plate / Plasticware color, one per add-on e.g. Donut sprinkles / toppings, Day-of contact); `crew_notes` (never
   shown to the customer); `show_details` (filled rows show on their quote page as "Your event details"). Printable
   crew event sheet: office /office/web/cateringquote/<pk>/sheet/ (button on the quote: where/who, payments status,
   menu without prices or minimum/discount lines, details with blanks to write in, crew notes).
   Still to do: calendar, reminders, Google Calendar sync of public events.
3. Fundraising - FIRST VERSION BUILT (Nov 28 2026), `web/fundraise.py` + templates `web/fr/`:
   - No passwords: coordinator dashboard = private link /group/<token>/; seller page = private link /me/<token>/;
     public order page /s/<CODE>/ (5-letter code, no 0/O/1/I); family sign-up /join/<JOINCODE>/.
   - Models Fundraiser (status setup/open/closed/delivered, dates, pickup, party_goal, team colors, is_demo),
     Seller (first name + last initial public; parent contact coordinator-only), Order (online/logged; payment
     cash/check/card/later; collected), OrderLine (prices from content.py, never from the form).
   - Card payment online once Square is set up (see Square below); also cash/check to the seller ("later") or the
     seller logs cash/check orders.
   - Settlement on the dashboard: Roundbelly's 60% of gross, card orders credited x 0.97, balance at delivery.
   - Packing sheet /group/<token>/packing/ (kitchen totals + one box list per seller). Flyers: `web/flyer.py` (ported
     prototype, team colors via team_palette, small print images in web/flyer_img, fonts in web/flyer_fonts),
     /me/<token>/flyer.pdf and /group/<token>/flyers.pdf (all sellers); /group/<token>/sample-flyer.pdf = unsaved "Sample S." seller, QR -> join page (dashboard "Sample flyer" link, works with no sellers). Coordinator can change team colors on the dashboard ("Your team colors" card, action colors, #rrggbb only).
   - Office: Fundraisers admin (links to send, totals), "Set up a fundraiser from this application" action.
   - Demo: `manage.py make_demo_fundraiser [--reset]` (runs on every deploy, only makes it if missing): Riverbend
     Raptors Volleyball (fake, purple/gold), 14 sellers, join code DEMO, DEMO banner on every page.
   - Emails (Nov 28 2026), `web/emails.py` + templates `web/email/` (plain text + simple HTML each): seller_welcome
     (parent gets seller page / order link / flyer on sign-up, on upload, or "Email it to the parent" on the dashboard),
     order_receipt (buyer, when they give an email - online or paper), seller_new_order (parent, online orders only),
     coordinator_welcome (office: Fundraisers list action "Email the coordinator their dashboard link"; attaches the How-To Guide PDF = web/static/web/guides/Raise-the-Dough-How-To-Guide.pdf via emails.ATTACH - re-export the guide doc to PDF and replace that file when the guide changes; dashboard video box also links it), group_message
     (dashboard "Email your families": presets open / last few days / pickup; one email per seller with their own links,
     reply-to the coordinator; sent in a background thread). Every email is logged in `EmailLog` (office "Email logs",
     with the full text); demo fundraisers NEVER send - logged as "demo". A failed email never breaks the page.
     Needs SMTP env vars on Render (EMAIL_HOST etc.); SITE_URL sets the address used in links.
   - Seller upload (`web/seller_import.py`): coordinator uploads .xlsx/.csv (columns found by heading words: student /
     player / first / last / parent / email / phone / cell / goal; "Last, First" and "First Last" split), preview page
     /group/<token>/import/ (skips duplicates + already signed up, flags bad emails), then add + optionally email every
     family. Blank template /group/<token>/seller-list-template.xlsx. Only the last INITIAL is kept. Max 500 rows / 2 MB.
   - Texting: none from the website (Adam, Nov 28: keep texting through the seller's own phone - "Text it" button).
   - Square card payments (Nov 28 2026), `web/square.py` + `web/payments.py`: Roundbelly's own Square account
     (env SQUARE_ACCESS_TOKEN, SQUARE_LOCATION_ID, SQUARE_ENVIRONMENT production|sandbox, SQUARE_WEBHOOK_SIGNATURE_KEY,
     SQUARE_WEBHOOK_URL, SQUARE_CARD_FEE_PCT=3). No token = no card choice anywhere. Square-hosted payment links only
     (no card data on our site). `SquareCheckout` = one trip to Square. Fundraiser card orders wait on the checkout
     and become a real Order (payment card, collected) ONLY once paid - unpaid ones never show anywhere. Buyers pay
     menu price; the group absorbs 3% (settlement credit x0.97) - Adam's choice. Paid = we GET the payment from
     Square: COMPLETED, same Square order, our location, amount >= what we asked; recorded once (select_for_update).
     Two triggers: buyer returning (/s/<code>/paid/<token>/, waiting page refreshes) and webhook /square/webhook/
     (signature checked). Order emails go out after payment. Demo fundraiser keeps its fake card choice.
   - Office pay links (`PaymentRequest`, /pay/<token>/): catering request action "Make a deposit pay link (25% of
     the estimate)" -> check amount -> "Save and email the pay link". Customer page: card (+3% fee line on Square)
     or check by mail (no fee). Paid -> request marked paid, catering office_notes stamped, thank-you to customer +
     alert to OFFICE_EMAIL. Office: Payment requests, Card payments (read-only).
   Still to do: sale auto-close, ERP sync, refunds (done in Square's dashboard for now).
4. Wholesale ordering - BUILT (Dec 1 2026), `web/wholesale.py` + templates `web/ws/`: `WholesaleCustomer` (business,
   contact, login email - stored lowercase, unique; address, delivery_notes shown to them, active) linked to a plain
   NON-staff Django User (`ensure_user`: username = email, unusable password until set; refuses an email used by
   staff or another store). Office: Wholesale customers -> action "Email a login invite" (set-password link via
   Django's token, PASSWORD_RESET_TIMEOUT 7 days) - login status column; special prices inline (`WholesalePrice`
   per flavor + size; else content.WHOLESALE standard Classics 5/6/7, Specialties 6/7/8, Works 7/8/9).
   /wholesale/login/ (only active stores; office logins refused there), /forgot/ (never says who has an account),
   /set-password/<uidb64>/<token>/, /order/ (grid at their prices, max 500 per box, MINIMUM 12 pizzas =
   content.WHOLESALE_MIN, live "add N more" note, delivery date (after today) + note, pay by card (Square, no fee,
   kind "wholesale" checkout -> order made only once paid, /wholesale/paid/<token>/) or pay on delivery),
   ?reorder=<pk> prefills, /orders/ + /orders/<pk>/ (own only, 404 otherwise). `WholesaleOrder` number W1000+pk,
   status new/confirmed/delivered/cancelled, paid flag; office actions mark confirmed / delivered / paid / cancelled.
   Emails ws_invite / ws_reset / ws_order (store) / ws_office_order (OFFICE_EMAIL). Orders are re-entered in the ERP
   by hand until stage 5. Public /wholesale/ page has a "Customer login" button.
   In-store signs (Dec 10 2026), `web/store_signs.py`: WholesaleCustomer.carries_flavors / carries_sizes (JSON lists,
   default = whole menu, 10/12/GF) set in the office (store form "In-store signs" checkboxes + Open buttons, admin URL
   /office/web/wholesalecustomer/<pk>/sign/<kind>/) or by the store at /wholesale/signs/ ("Signs & posters" nav).
   Kinds: poster (Letter PDF), door (5x7 in freezer-door WATERPROOF VINYL STICKER, removable adhesive, DOOR_IN -
   replaced the paper shelf talkers Dec 11: anything placed with the pizzas ends up on a freezer door, and static cling
   won't hold on cold damp glass (Adam's research); no price boxes, "BEHIND THIS DOOR" band), cling (8x12 in PDF for a sign shop, CLING_IN; drawn at 12x18 and scaled),
   circle (8 in round cling, CIRCLE_IN, curved "NOW CARRYING" / "IN OUR FREEZER AISLE"; photo = bus-trees.webp cropped
   past the 2 people at the table, logo set across the bus on a dark fade - store_signs.round_photo), corner (10 in door-corner
   triangle, CORNER_IN, page 1 bottom-left / page 2 bottom-right; LOGO ONLY (Adam, Dec 10: photos get chopped by a triangle) - dark
   triangle, logo turned 45 degrees along the long edge, "NOW CARRYING" above / "IN OUR FREEZER AISLE" below, thin red
   rim + yellow pinstripe = store_signs.corner_logo. Photo versions kept in corner() / CORNER_PHOTOS (bus, deluxe, oven)),
   corner_sheet (Letter PDF to print yourself on laser static cling, e.g. Avery 22844 white: two 8 in corner_logo decals
   per page forming a square that shares the diagonal cut, 2nd one upside down; page 1 left, page 2 right),
   social (1080 JPG "Now in the freezer aisle at <store>").
   Email sign proofs (Dec 11): office store page button "Email sign proofs to the store" (also a list action - one store
   -> the page, several -> sent with no note) -> /office/web/wholesalecustomer/<pk>/email-signs/ (to, note, which
   signs; default store_signs.PROOF_KINDS = all but the 10 in sign-shop corner) -> emails.wholesale_signs, kind
   "ws_signs", files attached (emails.send(files=...), ~3 MB), reply-to OFFICE_EMAIL, logged in Email logs. Only carried flavors/sizes show; price boxes blank (stores
   set shelf prices). Window cling, poster and social post tops = web/flyer_img/bus-logo.jpg (Adam's pick, Dec 10: the share picture with the logo
   already across the Bus, tagline cropped off; words centred below). Site colors + flyer fonts; other photo = web/flyer_img/bus.jpg (crop of bus-trees.webp, only 1024 px
   wide - a bigger original would print sharper on the cling).
5. ERP sync - the ERP (ch-erp, company RB) always starts the connection; the website never holds ERP credentials.
   Signed requests, scoped keys, ERP treats website data as untrusted drafts. Minors' contact info stays here.
Domain: LIVE on Render since Nov 28 2026. Registrar + DNS = Squarespace (nameservers switched from Wix): A @ 216.24.57.1,
www CNAME roundbellys-site.onrender.com, 5 Google MX, Google verification CNAME vqo7v42mzuv4.www, SPF / DKIM
(google._domainkey) / DMARC p=none. Wix DNS was also pointed at Render during the switch so the certificate could issue.
Render treats the root domain as primary (www redirects to it). Cancel Wix after 1-2 clean weeks.
