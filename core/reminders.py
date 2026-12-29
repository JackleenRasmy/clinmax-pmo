"""Follow-up reminders: one e-mail the day before a proposal's next follow-up date, until the client decides."""
import logging
import threading
import time
from datetime import timedelta

from django.conf import settings
from django.db import close_old_connections, transaction
from django.utils import timezone

log = logging.getLogger('pmo')
EVERY = 30 * 60  # seconds between checks while the system is in use
_lock, _last = threading.Lock(), [0.0]


def follow_ups(today=None):
    """Send the reminders that are due. Each follow-up date is reminded once. Returns how many were queued."""
    from projects.models import Project, Stage

    from .notify import queue
    today = today or timezone.localdate()
    due = (Project.objects.filter(stage__in=(Stage.PROPOSAL, Stage.AWARD), status=Project.Status.ACTIVE,
                                  next_follow_up__gte=today, next_follow_up__lte=today + timedelta(days=1))
           .values_list('pk', flat=True))
    sent = 0
    for pk in list(due):
        with transaction.atomic():
            p = Project.objects.select_for_update().get(pk=pk)
            if p.follow_up_reminded == p.next_follow_up or p.stage not in (Stage.PROPOSAL, Stage.AWARD):
                continue
            when = 'tomorrow' if p.next_follow_up > today else 'today'
            queue('follow_up', p, f'Follow up {when}: {p.name}', [
                f'Please follow up with {p.client or "the client"} on the proposal for {p.name} {when}, {p.next_follow_up:%A %d %B %Y}.',
                f'Submitted on: {p.proposal_submitted_on:%d %b %Y}' if p.proposal_submitted_on else 'Submitted on: not recorded',
                *([f'Client representative: {p.client_rep}'] if p.client_rep else []),
                *([f'Contact: {", ".join(x for x in (p.contact_phone, p.contact_email) if x)}'] if p.contact_phone or p.contact_email else []),
                '', 'After the follow-up, set the next follow-up date on the Proposal tab, or record the client decision on the Award tab.'])
            p.follow_up_reminded = p.next_follow_up
            p.save(update_fields=['follow_up_reminded'])
            sent += 1
    return sent


def maybe_run():
    """Called on requests: checks at most every 30 minutes, in the background, so no page waits for it."""
    if not getattr(settings, 'REMINDERS_IN_BACKGROUND', True):
        return
    now = time.monotonic()
    if now - _last[0] < EVERY or not _lock.acquire(blocking=False):
        return
    _last[0] = now

    def run():
        try:
            close_old_connections()
            follow_ups()
        except Exception:
            log.exception('Follow-up reminders failed; will retry')
        finally:
            close_old_connections()
            _lock.release()
    threading.Thread(target=run, daemon=True, name='reminders').start()


class ReminderMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        maybe_run()
        return self.get_response(request)
