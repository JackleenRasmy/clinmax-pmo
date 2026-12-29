import time

from django.core.management.base import BaseCommand

from core.notify import send_due
from core.reminders import follow_ups


class Command(BaseCommand):
    help = 'Send follow-up reminders that are due and waiting e-mails. With --loop it keeps running and checks every minute.'

    def add_arguments(self, parser):
        parser.add_argument('--loop', action='store_true')

    def handle(self, *a, **o):
        while True:
            reminded = follow_ups()
            if reminded:
                self.stdout.write(f'Follow-up reminders: {reminded}')
            sent, failed = send_due()
            if sent or failed:
                self.stdout.write(f'Sent {sent}, failed {failed}')
            if not o['loop']:
                return
            time.sleep(60)
