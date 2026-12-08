from django.core.management.base import BaseCommand

from web import quotes


class Command(BaseCommand):
    help = "Email the balance pay link for catering events whose balance is due (7 days before the event)."

    def handle(self, *args, **opts):
        self.stdout.write(f"Balance links sent: {quotes.send_due_balances()}")
