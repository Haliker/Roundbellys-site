from django.urls import path

from . import fundraise, payments, pictures, views, wholesale

app_name = "web"
urlpatterns = [
    path("", views.home, name="home"),
    path("catering/", views.catering, name="catering"),
    path("catering/date-check/", views.date_check, name="date_check"),
    path("events/", views.events, name="events"),
    path("our-pizza/", views.menu, name="menu"),
    path("fundraising/", views.fundraising, name="fundraising"),
    path("wholesale/", views.wholesale, name="wholesale"),
    path("about/", views.about, name="about"),
    path("contact/", views.contact, name="contact"),
    path("thanks/<slug:kind>/", views.thanks, name="thanks"),
    path("robots.txt", views.robots),
    path("img/<int:pk>/", pictures.serve, name="picture"),
    # Wholesale ordering (stores)
    path("wholesale/login/", wholesale.StoreLogin.as_view(), name="ws_login"),
    path("wholesale/logout/", wholesale.logout_view, name="ws_logout"),
    path("wholesale/forgot/", wholesale.forgot, name="ws_forgot"),
    path("wholesale/set-password/<uidb64>/<token>/", wholesale.SetPassword.as_view(), name="ws_set_password"),
    path("wholesale/order/", wholesale.order, name="ws_order"),
    path("wholesale/orders/", wholesale.orders, name="ws_orders"),
    path("wholesale/orders/<int:pk>/", wholesale.order_detail, name="ws_order_detail"),
    path("wholesale/paid/<str:token>/", wholesale.paid, name="ws_paid"),
    path("wholesale/signs/", wholesale.signs, name="ws_signs"),
    path("wholesale/signs/<str:kind>/", wholesale.sign_file, name="ws_sign_file"),
    # Payments
    path("pay/<str:token>/", payments.pay_page, name="pay"),
    path("quote/<str:token>/", payments.quote_page, name="quote"),
    path("pay/<str:token>/done/<str:co_token>/", payments.pay_done, name="pay_done"),
    path("square/webhook/", payments.webhook, name="square_webhook"),
    # Fundraisers
    path("s/<str:code>/", fundraise.order_page, name="order_page"),
    path("s/<str:code>/thanks/", fundraise.order_thanks, name="order_thanks"),
    path("s/<str:code>/paid/<str:token>/", fundraise.card_return, name="card_return"),
    path("join/<str:code>/", fundraise.join, name="join"),
    path("me/<str:token>/", fundraise.seller_home, name="seller_home"),
    path("me/<str:token>/order/", fundraise.seller_log, name="seller_log"),
    path("me/<str:token>/flyer.pdf", fundraise.seller_flyer, name="seller_flyer"),
    path("group/<str:token>/", fundraise.coordinator, name="coordinator"),
    path("group/<str:token>/packing/", fundraise.packing, name="packing"),
    path("group/<str:token>/import/", fundraise.seller_import, name="seller_import"),
    path("group/<str:token>/seller-list-template.xlsx", fundraise.import_template, name="import_template"),
    path("group/<str:token>/flyers.pdf", fundraise.all_flyers, name="all_flyers"),
    path("group/<str:token>/sample-flyer.pdf", fundraise.sample_flyer, name="sample_flyer"),
]
