"""Production server: waitress plus a background sender for the e-mail outbox."""
import logging
import threading
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

log = logging.getLogger('pmo')


def sender():
    from core.notify import send_due
    from core.reminders import follow_ups
    while True:
        try:
            close_old_connections()
            follow_ups()
            send_due()
        except Exception:
            log.exception('Sending notifications failed; will retry')
        time.sleep(60)


class Command(BaseCommand):
    help = 'Run the PMO with waitress (default port 8790)'

    def add_arguments(self, parser):
        parser.add_argument('--host', default='127.0.0.1')
        parser.add_argument('--port', type=int, default=8790)
        parser.add_argument('--threads', type=int, default=8)

    def handle(self, *a, **o):
        from waitress import serve
        from pmo.wsgi import application
        threading.Thread(target=sender, daemon=True, name='outbox').start()
        self.stdout.write(f'ClinMax PMO on http://{o["host"]}:{o["port"]}/  (Ctrl+C to stop)')
        serve(application, host=o['host'], port=o['port'], threads=o['threads'], max_request_body_size=60 * 1024 * 1024)
