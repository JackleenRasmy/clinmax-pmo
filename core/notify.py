"""E-mail outbox. Events write a row in the same transaction as the change; the worker sends it afterwards, so a mail
failure can never undo a milestone completion, and a rolled-back change never sends mail."""
import logging
import threading
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from .audit import record
from .models import Notification, NotificationRule

log = logging.getLogger('pmo')
MAX_ATTEMPTS = 6

# event: (label, mandatory, default role codes)
# One rule per route step: when the step is completed, the roles ticked on its row get one e-mail with all the details.
STEP_EVENTS = {
    'step_0': ('Intake completed (sent to Technical)', ['deputy_gm', 'technical_manager']),
    'step_1': ('Technical Review completed (plan approved, sent to Business Development)', ['deputy_gm', 'technical_manager', 'bd']),
    'step_3': ('Proposal completed (sent to the client)', ['deputy_gm', 'technical_manager']),
    'step_4': ('Award completed: awarded', ['deputy_gm', 'technical_manager', 'finance', 'pmo']),
    'step_not_awarded': ('Award completed: not awarded', ['deputy_gm', 'technical_manager', 'pmo']),
    'step_5': ('Baseline completed (approved, execution starts)', ['deputy_gm', 'technical_manager', 'technical', 'member', 'pmo', 'bd']),
    'step_6': ('Execution completed (closeout starts)', ['deputy_gm', 'technical_manager']),
    'step_7': ('Closeout completed (project closed)', ['deputy_gm', 'technical_manager', 'bd', 'finance', 'pmo']),
}
EVENTS = {k: (label, False, roles) for k, (label, roles) in STEP_EVENTS.items()}
EVENTS.update({
    'plan_submitted': ('Operational Plan waiting for Deputy GM approval', False, ['deputy_gm']),
    'plan_returned': ('Operational Plan returned to Technical', False, ['technical_manager', 'technical']),
    'proposal_review': ('Proposal waiting for BD Director approval', False, ['bd_director']),
    'proposal_approved': ('Proposal approved by the BD Director', False, ['bd']),
    'proposal_returned': ('Proposal returned by the BD Director', False, ['bd']),
    'baseline_submitted': ('Baseline waiting for approval', False, ['technical_manager']),
    'baseline_rejected': ('Baseline rejected', False, ['technical_manager', 'pmo']),
    'baseline_approved': ('Baseline revision approved', False, ['technical_manager', 'technical', 'member', 'pmo', 'bd']),
    'milestone_completed': ('Milestone completed', True, ['technical_manager', 'bd', 'finance', 'pmo', 'deputy_gm']),
    'closeout_technical': ('Closeout started: Technical Team', True, ['technical_manager', 'technical']),
    'closeout_financial': ('Closeout started: Financial Team', True, ['finance']),
    'hours_change_request': ('Change request in My Hours (hours changed)', False, ['technical_manager', 'deputy_gm', 'pmo', 'bd_director']),
    'follow_up': ('Proposal follow-up reminder (one day before the date)', False, ['bd']),
})
ACCOUNT_EVENTS = ('account_created', 'account_reset')
FOOTER = '\n\nOpen the project:'
# The step e-mail of the action in progress, per project, so other e-mails of the same action merge into it.
_local = threading.local()


def new_action(project):
    """Forget a step e-mail from an earlier action on this project."""
    getattr(_local, 'steps', {}).pop(project.pk, None)


def rule_for(event):
    """The rule of an event; created with its default roles the first time it is needed."""
    from accounts.models import Role
    label, mandatory, roles = EVENTS[event]
    rule, made = NotificationRule.objects.get_or_create(event=event, defaults={'label': label, 'mandatory': mandatory})
    if made:
        rule.roles.set(Role.objects.filter(code__in=roles))
    return rule


def recipients(rule, project):
    from accounts.models import User
    emails = []
    active = User.objects.filter(is_active=True).exclude(email='')
    owners = {'bd': project.bd_owner_id, 'technical_manager': project.technical_manager_id}
    for role in rule.roles.all():
        people = active.filter(roles=role)
        owner = owners.get(role.code)
        if owner and active.filter(pk=owner).exists():
            # The person assigned to the project gets it, whatever role they have; others with the role do not.
            people = active.filter(pk=owner)
        elif 'projects.view_all' not in role.permissions:
            on_project = people.filter(memberships__project=project) | people.filter(pk__in=[o for o in owners.values() if o])
            if 'projects.view_queue' in role.permissions and project.stage == 1 and not project.technical_manager_id:
                on_project = people  # a new intake nobody has picked up yet: everyone who may pick it up
            # Nobody with the role is on the project (e.g. Finance not on the team): everyone with the role is told.
            people = on_project if on_project.exists() else people
        emails += people.values_list('email', flat=True)
    emails += [e.strip() for e in rule.extra_emails.split(',') if e.strip()]
    return sorted({e.lower() for e in emails})


def queue_to(event, project, subject, lines, to, milestone=None, label=''):
    """One e-mail to the given addresses, whatever the event's rule says."""
    to = sorted({e.lower() for e in to})
    body = '\n'.join(lines + ['', f'Open the project: {settings.SITE_URL}/projects/{project.pk}/', '',
                              'Automatic message from the ClinMax PMO system.'])
    status = (Notification.Status.NO_RECIPIENT if not to else
              Notification.Status.PENDING if settings.EMAIL_CONFIGURED else Notification.Status.HELD)
    n = Notification.objects.create(event=event, project=project, milestone=milestone, recipients=to,
                                    subject=' '.join(subject.split())[:250], body=body, status=status)
    if status == Notification.Status.PENDING:
        send_soon(n.pk)
    record(None, 'notification_queued', f'{label or subject}: {n.get_status_display()}', project=project, milestone=milestone,
           new={'recipients': len(to), 'subject': n.subject})
    return n


def queue(event, project, subject, lines, milestone=None):
    rule = rule_for(event)
    if not (rule.enabled or rule.mandatory):
        return None
    to = recipients(rule, project)
    steps = getattr(_local, 'steps', {})
    if event not in STEP_EVENTS and to and project.pk in steps:
        # People who already get this action's step e-mail receive these lines in it, not as a second e-mail.
        step = Notification.objects.filter(pk=steps[project.pk]).first()
        shared = [e for e in to if step and e in step.recipients]
        if shared and FOOTER in step.body:
            step.body = step.body.replace(FOOTER, '\n\n' + rule.label + ':\n' + '\n'.join(lines) + FOOTER, 1)
            step.save(update_fields=['body'])
            to = [e for e in to if e not in shared]
            if not to:
                return step
    body = '\n'.join(lines + ['', f'Open the project: {settings.SITE_URL}/projects/{project.pk}/', '',
                              'Automatic message from the ClinMax PMO system.'])
    status = (Notification.Status.NO_RECIPIENT if not to else
              Notification.Status.PENDING if settings.EMAIL_CONFIGURED else Notification.Status.HELD)
    n = Notification.objects.create(event=event, project=project, milestone=milestone, recipients=to,
                                    subject=' '.join(subject.split())[:250], body=body, status=status)
    if status == Notification.Status.PENDING:
        send_soon(n.pk)  # sent right after the change is saved; the outbox sender retries if it fails
    record(None, 'notification_queued', f'{rule.label}: {n.get_status_display()}', project=project, milestone=milestone,
           new={'recipients': len(to), 'subject': n.subject})
    if event in STEP_EVENTS:
        if not hasattr(_local, 'steps'):
            _local.steps = {}
        _local.steps[project.pk] = n.pk
        transaction.on_commit(lambda pk=project.pk: _local.steps.pop(pk, None))
    return n


def step_done(user, project, event, done, now, details=()):
    """E-mail the roles ticked for this route step that it was completed."""
    from projects.models import TEAM
    rule = rule_for(event)
    names_ok = all('names.view' in r.permissions for r in rule.roles.all())  # managers see names; others a title and ID
    who = (str(user) if names_ok else user.label_for(None)) if user else 'the system'
    lines = [f'Project: {project.name} ({project.code})', f'Client: {project.client or "not given"}',
             f'Completed step: {done}', f'Completed by: {who}', f'Completed on: {timezone.localtime():%d %b %Y %H:%M}',
             f'Next step: {now}' + (f' (with {TEAM[project.stage]})' if project.stage < len(TEAM) and not now.startswith('none') else '')]
    lines += list(details)
    return queue(event, project, f'Step completed: {done} ({project.name})', lines)


def add_to_step(project, lines):
    """Add details to the step e-mail of the action in progress (no-op when that step's e-mail is switched off)."""
    pk = getattr(_local, 'steps', {}).get(project.pk)
    step = Notification.objects.filter(pk=pk).first() if pk else None
    if step and FOOTER in step.body:
        step.body = step.body.replace(FOOTER, '\n' + '\n'.join(lines) + FOOTER, 1)
        step.save(update_fields=['body'])


def account_email(user, password, reset=False, by=None):
    """Send a new user (or a user whose password was reset) the temporary password at once.
    The password is never stored: the kept copy of the message shows dots instead."""
    if not user.email:
        return None
    event = 'account_reset' if reset else 'account_created'
    subject = 'Your ClinMax PMO password was reset' if reset else 'Your ClinMax PMO account'
    body = '\n'.join([
        f'Hello {user.full_name or user.username},', '',
        'Your password for the ClinMax PMO system was reset.' if reset else 'An account was created for you in the ClinMax PMO system.', '',
        f'Sign in: {settings.SITE_URL}/login/', f'Username: {user.username}', f'Temporary password: {password}', '',
        'This password works for one sign-in only: you will choose your own password straight after. Do not share it.', '',
        'Automatic message from the ClinMax PMO system.'])
    n = Notification(event=event, recipients=[user.email], subject=subject, attempts=1,
                     body=body.replace(password, '•••••••• (not stored)'))
    if not settings.EMAIL_CONFIGURED:
        n.status = Notification.Status.HELD
    else:
        try:
            send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=False)
        except Exception as exc:
            n.status, n.last_error = Notification.Status.FAILED, f'{exc.__class__.__name__}: {exc}'[:300]
            log.warning('Account e-mail to user %s failed: %s', user.pk, exc.__class__.__name__)
        else:
            n.status, n.sent_at = Notification.Status.SENT, timezone.now()
    n.save()
    record(by, 'notification_' + n.status.lower(), f'{subject} ({user.username})', new={'recipient': user.email})
    return n


def send_one(pk):
    """Send one waiting message. Returns True (sent), False (failed, will be retried) or None (not due or taken)."""
    # Claim by pushing next_attempt forward, so a second sender does not send the same message.
    claimed = Notification.objects.filter(pk=pk, status=Notification.Status.PENDING, next_attempt__lte=timezone.now()
                                          ).update(next_attempt=timezone.now() + timedelta(minutes=5))
    if not claimed:
        return None
    n = Notification.objects.get(pk=pk)
    n.attempts += 1
    ok = True
    try:
        send_mail(n.subject, n.body, settings.DEFAULT_FROM_EMAIL, n.recipients, fail_silently=False)
    except Exception as exc:
        ok = False
        n.last_error = f'{exc.__class__.__name__}: {exc}'[:300]
        if n.attempts >= MAX_ATTEMPTS:
            n.status = Notification.Status.FAILED
        else:
            n.next_attempt = timezone.now() + timedelta(minutes=2 ** n.attempts)
        log.warning('Notification %s failed: %s', n.pk, exc.__class__.__name__)
    else:
        n.status, n.sent_at, n.last_error = Notification.Status.SENT, timezone.now(), ''
    with transaction.atomic():
        n.save()
        if n.status != Notification.Status.PENDING:
            record(None, 'notification_' + n.status.lower(), n.subject, project=n.project, milestone=n.milestone)
    return ok


def send_due(limit=50):
    """Send waiting messages. Returns (sent, failed)."""
    sent = failed = 0
    if not settings.EMAIL_CONFIGURED:
        return sent, failed
    due = Notification.objects.filter(status=Notification.Status.PENDING, next_attempt__lte=timezone.now())
    for pk in list(due.order_by('created').values_list('pk', flat=True)[:limit]):
        result = send_one(pk)
        sent += result is True
        failed += result is False
    return sent, failed


def send_soon(pk):
    """Send a new message as soon as its change is saved, without making the person wait for the mail server.
    If it fails, it stays in the outbox and the regular sender retries it."""
    def run():
        from django.db import close_old_connections
        try:
            send_one(pk)
            send_due(limit=20)  # also retries older messages that are due, so retries happen even without start_pmo.bat
        except Exception:
            log.exception('Sending notification %s failed; it stays in the outbox', pk)
        finally:
            close_old_connections()

    def start():
        if getattr(settings, 'EMAIL_SEND_IN_BACKGROUND', True):
            threading.Thread(target=run, daemon=True, name=f'mail-{pk}').start()
        else:
            run()
    transaction.on_commit(start)


def requeue(n, user):
    if n.event in ACCOUNT_EVENTS:
        return  # the password was not stored; reset it again to send a new one
    if not settings.EMAIL_CONFIGURED:
        n.status = Notification.Status.HELD
    else:
        n.status, n.attempts, n.next_attempt = Notification.Status.PENDING, 0, timezone.now()
    if not n.recipients:
        n.recipients = recipients(rule_for(n.event), n.project)
        if not n.recipients:
            n.status = Notification.Status.NO_RECIPIENT
    n.save()
    record(user, 'notification_requeued', n.subject, project=n.project, milestone=n.milestone)
