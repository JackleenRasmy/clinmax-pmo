"""The only place where a project moves. Every action checks the role, the stage and the open points on a locked row,
then writes the change, the audit entry and the notifications in one transaction."""
import datetime as dt
import re
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from accounts.models import User
from baseline.models import Baseline, BaselineLine
from closeout.models import FINANCIAL, TECHNICAL, Closeout
from core.audit import record
from core.errors import AccessDenied, RuleError
from core.models import Settings
from core.models import Notification
from core.notify import add_to_step, new_action, queue, queue_to, step_done
from documents.models import Document, DocumentVersion
from execution.metrics import for_project
from execution.models import Allocation, Deliverable, HourEntry, Milestone, progress_of
from finance.models import OtherCost, Proposal, ProposalLine
from planning import lines as L
from planning.models import Plan, PlanLine

from .access import require
from .models import Membership, Project, Stage

INTAKE_TEXT = ('scope', 'deliverables', 'requirements', 'notes')
PHONE = re.compile(r'^\+?[0-9 ()\-./]{6,40}$')
F = L.F


def need_text(text, message):
    text = (text or '').strip()
    if not text:
        raise RuleError(message)
    return text


def locked(user, project, perm, *stages, held=False):
    new_action(project)  # e-mails of this action merge only into this action's step e-mail
    p = Project.objects.select_for_update().get(pk=project.pk)
    require(user, p, perm)
    if p.status != Project.Status.ACTIVE and not (held and p.status == Project.Status.ON_HOLD):
        raise RuleError(f'The project is {p.get_status_display().lower()}, so it cannot be changed.')
    if stages and p.stage not in stages:
        raise RuleError(f'This is not possible while the project is in {p.stage_name}.')
    return p


def move(user, p, stage, summary, reason=''):
    old, was = p.stage_name, p.stage
    forward = stage > p.stage
    p.stage = stage
    p.save()
    record(user, 'stage_changed', summary, old={'stage': old}, new={'stage': p.stage_name}, reason=reason, project=p)
    if forward:
        step_done(user, p, f'step_{was}', old, p.stage_name if p.stage < Stage.CLOSED else 'none, the project is closed')


PLAN_SENT, PLAN_OK = 'Submitted to the Deputy GM', 'Approved by the Deputy GM'


def checks(p):
    """[(done, text)] for the current stage. The screen shows this list and the workflow enforces the same list."""
    s = p.stage
    if s == Stage.INTAKE:
        if p.rfb_requested is False:  # every field is optional; only "No RFB" keeps the project here
            return [(False, 'No RFB requested: the project stays at First Interaction')]
        return [(True, 'First Interaction fields are optional')]
    if s == Stage.TECHNICAL:
        plan = p.plans.filter(status__in=('DRAFT', 'SUBMITTED')).first()
        rows = list(plan.lines.all()) if plan else []
        return [(bool(p.technical_manager_id), 'Team assigned'),
                (bool(rows) and not L.plan_gaps(rows), 'Every milestone has a timeline and hours per role'),
                (bool(plan and plan.status == 'SUBMITTED'), PLAN_SENT), (False, PLAN_OK)]
    if s == Stage.PROPOSAL:
        return [(p.proposal_review == 'APPROVED', 'Approved by the BD Director'),
                (p.proposal_submitted is True, 'Submitted by Business Development'),
                (bool(p.proposal_submitted_on), 'Submission date recorded')]
    if s == Stage.AWARD:
        return [(True, 'Proposal submitted to the client'), (p.status == Project.Status.NOT_AWARDED, 'Client answer recorded')]
    if s == Stage.BASELINE:
        b = p.baselines.filter(status__in=Baseline.OPEN).first()
        rows = list(b.lines.all()) if b else []
        return [(bool(rows) and not L.gaps(rows), 'Hours and dates complete'),
                (bool(rows) and all(r.user_id for r in rows), 'Every role has a person'),
                (bool(b and b.status == 'SUBMITTED'), 'Submitted for approval'), (False, 'Approved by the Technical Manager')]
    if s == Stage.EXECUTION:
        return [(m.done, f'{m.name}: {m.get_status_display().lower()}') for m in p.milestones.filter(active=True)]
    if s == Stage.CLOSEOUT:
        c = p.closeout
        return [(True, 'All milestones completed'), (bool(c.technical_at), 'Technical closeout'),
                (bool(c.financial_at), 'Financial closeout')]
    return [(True, 'Technical closeout'), (True, 'Financial closeout'), (True, 'Full history kept, read-only')]


def enforce(p, skip=()):
    raise_for = [t for ok, t in checks(p) if not ok and t not in skip]
    if raise_for:
        raise RuleError('Still open: ' + '; '.join(raise_for) + '.')


# ---------------------------------------------------------------- intake
def free_code(base):
    code, n = base, 1
    while Project.objects.filter(code=code).exists():
        n += 1
        code = f'{base}-{n}'
    return code


def intake_code(client, day):
    word = re.sub(r'[^A-Z0-9]', '', (client or 'NEW').upper().split()[0])[:12] if (client or 'NEW').split() else 'NEW'
    return free_code(f'PRE-{word or "NEW"}-{day:%Y%m%d}')


@transaction.atomic
def create_project(user, name, client='', department=None):
    if not user.has('intake.edit'):
        raise AccessDenied('Your role does not allow creating projects.')
    name = need_text(name, 'Write the project name, or upload a document.')
    p = Project.objects.create(code=intake_code(client, timezone.localdate()), name=name[:200], client=(client or '').strip()[:150],
                               department=department, bd_owner=user)
    record(user, 'project_created', 'Created the project', new={'name': p.name, 'client': p.client}, project=p)
    return p


@transaction.atomic
def save_intake(user, project, values):
    p = locked(user, project, 'intake.edit', Stage.INTAKE)
    problems = []
    before = {k: getattr(p, k) for k in values if hasattr(p, k)}
    before['department'] = str(p.department or '')
    for k in INTAKE_TEXT:
        if k in values:
            setattr(p, k, values[k].strip())
    if 'name' in values:
        p.name = need_text(values['name'], 'Write the project name.')[:200]
    if 'client_rep' in values:
        p.client_rep = values['client_rep'].strip()[:150]
    if 'contact_phone' in values:
        p.contact_phone = values['contact_phone'].strip()[:40]
        if p.contact_phone and not PHONE.match(p.contact_phone):
            problems.append('Client phone: use digits, spaces, + ( ) or - only.')
    if 'contact_email' in values:
        p.contact_email = values['contact_email'].strip()[:200]
        if p.contact_email:
            try:
                validate_email(p.contact_email)
            except ValidationError:
                problems.append('Client e-mail: write a valid e-mail address, such as name@company.com.')
    if 'interaction_date' in values:
        p.interaction_date = L.date(values['interaction_date'], 'Date', problems)
        if p.interaction_date and p.interaction_date > timezone.localdate():
            problems.append('Date: the first interaction cannot be in the future.')
    if 'rfb_requested' in values:
        p.rfb_requested = {'yes': True, 'no': False}.get(values['rfb_requested'])
    if 'rfb_due' in values:
        p.rfb_due = L.date(values['rfb_due'], 'Due date', problems)
    if 'department' in values:
        p.department = values['department']
    if problems:
        raise RuleError(*problems)
    if 'client' in values and values['client'].strip()[:150] != p.client:
        p.client = values['client'].strip()[:150]
        p.code = intake_code(p.client, timezone.localtime(p.created).date())
    p.save()
    after = {k: getattr(p, k) for k in before if k != 'department'} | {'department': str(p.department or '')}
    from core.audit import changes
    old, new = changes(before, after)
    if new:
        record(user, 'intake_saved', 'Updated the intake', old=old, new=new, project=p)
    return p


@transaction.atomic
def submit_intake(user, project):
    p = locked(user, project, 'intake.submit', Stage.INTAKE)
    if p.rfb_requested is False:
        raise RuleError('No RFB was requested, so the project stays at First Interaction. Choose Yes when the client asks for an RFB.')
    enforce(p)
    move(user, p, Stage.TECHNICAL, 'Submitted the intake to Technical')
    add_to_step(p, ['', f'{p.name} ({p.client}) is ready for technical review.'])


# ---------------------------------------------------------------- technical
@transaction.atomic
def assign_team(user, project, manager_id, member_ids):
    p = locked(user, project, 'team.assign', Stage.TECHNICAL, Stage.PROPOSAL, Stage.AWARD,
               Stage.BASELINE, Stage.EXECUTION)
    manager = User.objects.filter(pk=manager_id or 0, is_active=True).first()
    if not manager or not manager.has('plan.edit'):
        raise RuleError('Choose a technical manager.')
    members = set(User.objects.filter(pk__in=[m for m in member_ids if str(m).isdigit()], is_active=True).values_list('pk', flat=True))
    members.add(manager.pk)
    before = set(p.memberships.values_list('user', flat=True))
    planned = set(Allocation.objects.filter(milestone__project=p).values_list('user', flat=True))
    if (before - members) & planned:
        raise RuleError('Someone you removed still has planned hours. Change the baseline first.')
    p.memberships.exclude(user__in=members).delete()
    Membership.objects.bulk_create([Membership(project=p, user_id=m) for m in members - before])
    p.technical_manager = manager
    p.save()
    record(user, 'team_assigned', 'Assigned the project team', old={'people': sorted(before)}, new={'people': sorted(members)}, project=p)


def next_version(manager):
    last = manager.order_by('-version').first()
    return last.version + 1 if last else 1


@transaction.atomic
def save_plan(user, project, rows, document=None):
    """Hand edits update the open draft; a confirmed upload starts a new version."""
    p = locked(user, project, 'plan.edit', Stage.TECHNICAL)
    if p.plans.filter(status='SUBMITTED').exists():
        raise RuleError("The plan is waiting for the Deputy GM's approval. It can change once it is returned.")
    lines = L.clean(rows, weeks=True)
    plan = p.plans.filter(status='DRAFT').first()
    old = {'version': plan.version, 'hours': plan.total} if plan else None
    if plan and document:
        plan.status = 'REPLACED'
        plan.save()
        plan = None
    if not plan:
        plan = Plan.objects.create(project=p, version=next_version(p.plans), created_by=user, document=document)
    plan.save()
    plan.lines.all().delete()
    PlanLine.objects.bulk_create([PlanLine(plan=plan, **{k: r[k] for k in (
        'order', 'milestone_name', 'weeks', 'deliverable', 'role', 'hours', 'source')}) for r in lines])
    record(user, 'plan_saved', f'Saved Operational Plan version {plan.version}', old=old,
           new={'version': plan.version, 'hours': plan.total, 'rows': len(lines)}, project=p,
           document=document.document if document else None)
    return plan


@transaction.atomic
def submit_plan(user, project):
    p = locked(user, project, 'plan.edit', Stage.TECHNICAL)
    plan = p.plans.filter(status='DRAFT').first()
    problems = ([] if p.technical_manager_id else ['Choose the technical manager and press "Save team".'])
    problems += L.plan_gaps(list(plan.lines.all()) if plan else [])  # say exactly what is missing, row by row
    if problems:
        raise RuleError(*problems)
    enforce(p, skip=(PLAN_SENT, PLAN_OK))
    plan.status = 'SUBMITTED'  # waits for the Deputy GM
    attached = DocumentVersion.objects.filter(document__project=p, document__kind='PLAN').order_by('-uploaded_at', '-id').first()
    if attached:
        plan.document = attached
    plan.save()
    record(user, 'plan_submitted', f'Submitted Operational Plan version {plan.version} to the Deputy GM', new={'hours': plan.total}, project=p)
    queue('plan_submitted', p, f'Operational Plan waiting for approval: {p.name}',
          [f'Operational Plan version {plan.version} of {p.name} is waiting for your decision.', f'Total hours: {F(plan.total)}'])


@transaction.atomic
def decide_plan(user, project, approve, note=''):
    """The Deputy GM approves the plan (the project moves to Proposal) or returns it to Technical with a reason."""
    p = locked(user, project, 'plan.approve', Stage.TECHNICAL)
    plan = p.plans.filter(status='SUBMITTED').first()
    if not plan:
        raise RuleError('No Operational Plan is waiting for a decision.')
    if not approve:
        note = need_text(note, 'Write why the plan is returned.')
        plan.status, plan.return_reason = 'DRAFT', note[:2000]  # back to Technical to change and submit again
        plan.save()
        record(user, 'plan_returned', f'Returned Operational Plan version {plan.version}', reason=note, project=p)
        queue('plan_returned', p, f'Operational Plan returned: {p.name}',
              [f'The Deputy GM returned Operational Plan version {plan.version} of {p.name}.', f'Reason: {note}'])
        return plan
    plan.status = 'ACCEPTED'
    plan.save()
    record(user, 'plan_approved', f'Approved Operational Plan version {plan.version}', new={'hours': plan.total}, project=p)
    move(user, p, Stage.PROPOSAL, f'Approved Operational Plan version {plan.version}')
    add_to_step(p, ['', f'The Deputy GM approved the Operational Plan of {p.name}. Business Development can prepare and upload the Proposal.'])
    return plan


@transaction.atomic
def save_proposal(user, project, data, rows, document=None):
    p = locked(user, project, 'proposal.edit', Stage.PROPOSAL, Stage.AWARD)
    problems, lines = [], []
    amount = L.number(data.get('amount'), 'Amount', problems, Decimal('999999999999'))
    if not problems and not amount:
        problems.append('Write the proposal amount.')
    currency = (data.get('currency') or 'USD').strip().upper()
    if not re.fullmatch(r'[A-Z]{3}', currency):
        problems.append('Use a three-letter currency code, for example USD.')
    valid = L.date(data.get('valid_until'), 'Valid until', problems)
    for i, r in enumerate(rows, 1):
        if not (r.get('role') or r.get('hours') or r.get('amount')):
            continue
        if not r.get('role'):
            problems.append(f'Row {i}: write the role.')
        lines.append(ProposalLine(role=(r.get('role') or '')[:80], hours=L.number(r.get('hours'), f'Row {i}, hours', problems, 999999),
                                  amount=L.number(r.get('amount'), f'Row {i}, amount', problems, Decimal('999999999999'))))
    if problems:
        raise RuleError(*problems)
    prev = p.proposals.first()
    if document is None:
        document = DocumentVersion.objects.filter(document__project=p, document__kind='PROPOSAL').order_by('-uploaded_at', '-id').first()
    prop = Proposal.objects.create(project=p, version=next_version(p.proposals), amount=amount, currency=currency, valid_until=valid,
                                   notes=(data.get('notes') or '').strip(), document=document, created_by=user)
    for x in lines:
        x.proposal = prop
    ProposalLine.objects.bulk_create(lines)
    record(user, 'proposal_saved', f'Saved Financial Proposal version {prop.version}', has_money=True, project=p,
           old={'amount': prev.amount} if prev else None, new={'amount': amount, 'currency': currency},
           document=document.document if document else None)
    if p.stage == Stage.AWARD:
        move(user, p, Stage.PROPOSAL, 'Prepared a new proposal version for the client')
    return prop


@transaction.atomic
def save_submission(user, project, values):
    """The Proposal step: submitted or not, the submission date and the next follow-up date (also kept up to date during Award)."""
    p = locked(user, project, 'proposal.edit', Stage.PROPOSAL, Stage.AWARD)
    problems, today = [], timezone.localdate()
    before = {'submitted': p.proposal_submitted, 'submitted_on': p.proposal_submitted_on, 'next_follow_up': p.next_follow_up}
    if 'submitted' in values:
        p.proposal_submitted = {'yes': True, 'no': False}.get(values['submitted'])
    if 'submitted_on' in values:
        p.proposal_submitted_on = L.date(values['submitted_on'], 'Submission date', problems)
        if p.proposal_submitted_on and p.proposal_submitted_on > today:
            problems.append('Submission date: it cannot be in the future.')
    if 'next_follow_up' in values:
        day = L.date(values['next_follow_up'], 'Next follow-up date', problems)
        if day and day < today and day != p.next_follow_up:
            problems.append('Next follow-up date: choose today or a later date.')
        if day != p.next_follow_up:
            p.follow_up_reminded = None  # a new date gets its own reminder
        p.next_follow_up = day
    if p.stage == Stage.AWARD and p.proposal_submitted is not True:
        problems.append('The proposal is already with the client, so "Submitted" stays Yes.')
    if p.stage == Stage.PROPOSAL and p.proposal_submitted and not before['submitted'] and p.proposal_review != 'APPROVED':
        problems.append('The BD Director must approve the proposal before it is submitted to the client.')
    if problems:
        raise RuleError(*problems)
    p.save()
    from core.audit import changes
    old, new = changes(before, {'submitted': p.proposal_submitted, 'submitted_on': p.proposal_submitted_on, 'next_follow_up': p.next_follow_up})
    if new:
        record(user, 'proposal_updated', 'Updated the proposal submission and follow-up', old=old, new=new, project=p)
    return p


def past_date(text, label):
    problems = []
    day = L.date(text, label, problems)
    if problems:
        raise RuleError(*problems)
    if not day:
        raise RuleError(f'{label}: choose the date.')
    if day > timezone.localdate():
        raise RuleError(f'{label} cannot be in the future.')
    return day


def proposal_file(p):
    return DocumentVersion.objects.filter(document__project=p, document__kind='PROPOSAL').order_by('-uploaded_at', '-id').first()


@transaction.atomic
def ask_proposal_approval(user, project):
    p = locked(user, project, 'proposal.edit', Stage.PROPOSAL)
    if p.proposal_review == 'WAITING':
        raise RuleError('The proposal is already waiting for the BD Director.')
    if p.proposal_review == 'APPROVED':
        raise RuleError('The proposal is already approved.')
    f = proposal_file(p)
    if not f:
        raise RuleError('Upload the Proposal first.')
    p.proposal_review, p.proposal_review_note, p.proposal_reviewed_by, p.proposal_reviewed_at = 'WAITING', '', None, None
    p.save()
    record(user, 'proposal_sent_for_approval', 'Sent the proposal to the BD Director for approval', new={'file': f.original_name}, project=p)
    queue('proposal_review', p, f'Proposal waiting for approval: {p.name}',
          [f'The proposal of {p.name} ({p.client or "no client"}) is waiting for your approval.', f'File: {f.original_name} (version {f.number})'])


@transaction.atomic
def decide_proposal(user, project, approve, note=''):
    p = locked(user, project, 'proposal.approve', Stage.PROPOSAL)
    if p.proposal_review != 'WAITING':
        raise RuleError('No proposal is waiting for a decision.')
    note = need_text(note, 'Write why the proposal is returned.') if not approve else (note or '').strip()
    p.proposal_review = 'APPROVED' if approve else 'RETURNED'
    p.proposal_review_note, p.proposal_reviewed_by, p.proposal_reviewed_at = note[:2000], user, timezone.now()
    p.save()
    if approve:
        record(user, 'proposal_approved', 'Approved the proposal', reason=note, project=p)
        queue('proposal_approved', p, f'Proposal approved: {p.name}',
              [f'The BD Director approved the proposal of {p.name}. It can be submitted to the client.'] + ([f'Note: {note}'] if note else []))
    else:
        record(user, 'proposal_returned', 'Returned the proposal', reason=note, project=p)
        queue('proposal_returned', p, f'Proposal returned: {p.name}',
              [f'The BD Director returned the proposal of {p.name}.', f'Reason: {note}', 'Upload the corrected proposal and send it for approval again.'])


def proposal_replaced(user, p):
    """A new proposal file during the Proposal step needs a new approval."""
    if p.stage == Stage.PROPOSAL and p.proposal_review in ('WAITING', 'APPROVED'):
        Project.objects.filter(pk=p.pk).update(proposal_review='', proposal_reviewed_by=None, proposal_reviewed_at=None)
        record(user, 'proposal_review_reset', 'A new proposal file was uploaded, so it needs a new approval', project=p)


@transaction.atomic
def send_proposal(user, project):
    p = locked(user, project, 'proposal.decide', Stage.PROPOSAL)
    enforce(p)
    move(user, p, Stage.AWARD, 'Submitted the proposal to the client')
    add_to_step(p, ['', f'Submitted on: {p.proposal_submitted_on:%d %b %Y}',
                    f'Next follow-up: {p.next_follow_up:%d %b %Y}' if p.next_follow_up else 'Next follow-up: not set'])


@transaction.atomic
def decide(user, project, decision, day, reference='', amount='', reason=''):
    p = locked(user, project, 'proposal.decide', Stage.AWARD)
    day = past_date(day, 'Award date')
    prop = p.proposals.first()
    sent = p.proposal_submitted_on or (prop.sent_on if prop else None)
    if sent and day < sent:
        raise RuleError('The award date is before the proposal was submitted.')
    if decision == 'no':
        reason = (reason or '').strip()  # optional
        p.status, p.status_reason, p.decision_date = Project.Status.NOT_AWARDED, reason, day
        p.save()
        step_done(user, p, 'step_not_awarded', 'Award (not awarded)', 'none, the project was not awarded',
                  ['', 'The client did not award the project.'] + ([f'Reason: {reason}'] if reason else []))
        record(user, 'not_awarded', 'Recorded the client decision', old={'status': 'Active'}, new={'status': 'Not awarded', 'date': day},
               reason=reason, project=p)
        return p
    if decision != 'yes':
        raise RuleError('Choose Awarded or Not awarded.')
    problems = []
    reference = (reference or '').strip()  # optional: the signed order itself is attached as a file
    value = L.number(amount, 'Approved amount', problems, Decimal('999999999999')) if str(amount or '').strip() else (prop.amount if prop else None)
    if problems:
        raise RuleError(*problems)
    old_code = p.code
    prefix = f'CMX-{day.year}-'
    used = [int(m.group(1)) for c in Project.objects.filter(code__startswith=prefix).values_list('code', flat=True)
            if (m := re.match(prefix + r'(\d+)', c))]
    p.code = f'{prefix}{max(used, default=0) + 1:03d}-{p.department.code if p.department else "GEN"}'
    p.reference, p.decision_date, p.approved_amount = reference[:80], day, value
    if value:
        record(user, 'amount_approved', 'Recorded the approved amount', new={'amount': value, 'currency': prop.currency if prop else ''},
               project=p, has_money=True)
    record(user, 'awarded', 'Recorded the award', old={'code': old_code}, new={'code': p.code, 'reference': p.reference, 'date': day}, project=p)
    move(user, p, Stage.BASELINE, 'Project awarded')
    b = Baseline.objects.create(project=p, version=1, created_by=user, reason='Original baseline')
    plan = p.plans.filter(status='ACCEPTED').first()
    lines = list(plan.lines.all())
    # Each deliverable's weeks become dates: deliverables follow each other from the award date. The baseline can change them.
    dates = L.deliverable_dates(lines, day)
    BaselineLine.objects.bulk_create([BaselineLine(
        baseline=b, order=r.order, milestone_name=r.milestone_name, deliverable=r.deliverable,
        start=dates[(r.milestone_name, r.deliverable)][0], due=dates[(r.milestone_name, r.deliverable)][1],
        role=r.role, hours=r.hours, source=f'Operational Plan version {plan.version}') for r in lines])
    add_to_step(p, ['', f'Project code: {p.code}', 'Please prepare the baseline within 10 calendar days.'])
    return p


# ---------------------------------------------------------------- baseline
@transaction.atomic
def save_baseline(user, project, rows, document=None, extra=None):
    p = locked(user, project, 'baseline.edit', Stage.BASELINE, Stage.EXECUTION)
    b = p.baselines.filter(status='DRAFT').first()
    if not b:
        raise RuleError('There is no draft baseline to edit.')
    lines = L.clean(rows)
    if document is not None:
        b.document, b.extra = document, extra or {}
        b.save()
    users = {str(u.pk): u for u in User.objects.filter(is_active=True)}
    mids = {} if b.is_addition else {str(m.pk): m for m in p.milestones.filter(active=True)}
    old = b.total
    b.lines.all().delete()
    BaselineLine.objects.bulk_create([BaselineLine(
        baseline=b, user=users.get(r['user']), milestone=mids.get(r['mid']),
        **{k: r[k] for k in ('order', 'milestone_name', 'start', 'due', 'deliverable', 'role', 'hours', 'source')}) for r in lines])
    record(user, 'baseline_saved', f'Saved baseline version {b.version}' + (f' from {document.original_name}' if document else ''),
           old={'hours': old}, new={'hours': b.total}, project=p, document=document.document if document else None)
    return b


def hours_differ(p, b):
    """Text when the first baseline does not match the hours the client was offered."""
    prop = p.proposals.first()
    if b.version == 1 and prop and prop.hours is not None and prop.hours != b.total:
        return f'The baseline has {F(b.total)} hours but the proposal has {F(prop.hours)}.'
    return ''


def baseline_groups(b):
    groups = {}
    for r in b.lines.select_related('user', 'milestone'):
        groups.setdefault(r.milestone_name, []).append(r)
    return groups


def finance_users(p):
    """Active Finance people with an e-mail: those on the project, or every Finance person when none is on it."""
    fin = User.objects.filter(is_active=True, roles__code='finance').exclude(email='').distinct()
    return list(fin.filter(memberships__project=p).distinct()) or list(fin)


def reported_to_finance(m):
    """The completion e-mail of the milestone that reached a Finance person (sent, or on its way), or None."""
    fin = {e.lower() for e in User.objects.filter(is_active=True, roles__code='finance').exclude(email='').values_list('email', flat=True)}
    for n in Notification.objects.filter(milestone=m, event='milestone_completed', status__in=('SENT', 'PENDING')):
        if fin & {e.lower() for e in n.recipients}:
            return n
    return None


def earlier_open(p):
    """Why a milestone cannot be added yet: the earlier milestones must be completed and reported to Finance."""
    for m in p.milestones.filter(active=True).order_by('order', 'id'):
        if not m.done:
            return f'A new milestone can be added only after "{m.name}" is completed and reported to Finance.'
        if not reported_to_finance(m):
            return f'A new milestone can be added only after "{m.name}" is reported to Finance. Use "Send to Finance" on it in the Execution tab.'
    return ''


def addition_problems(p, b):
    out = [x for x in [earlier_open(p)] if x]
    names = b.names
    if not names:
        out.append('Add the new milestone with its deliverables, dates, roles, people and hours.')
    taken = {m.name.casefold() for m in p.milestones.filter(active=True)}
    out += [f'"{n}" already exists. Give the new milestone another name.' for n in names if n.casefold() in taken]
    return out


@transaction.atomic
def start_addition(user, project):
    p = locked(user, project, 'baseline.edit', Stage.EXECUTION)
    if p.baselines.filter(status__in=Baseline.OPEN).exists():
        raise RuleError('A baseline change or milestone addition is already open. Finish it first.')
    if why := earlier_open(p):
        raise RuleError(why)
    b = Baseline.objects.create(project=p, version=next_version(p.baselines), kind=Baseline.Kind.ADD, created_by=user,
                                reason='New milestone')
    record(user, 'baseline_started', 'Started a milestone addition', project=p)
    return b


def revision_conflicts(p, b):
    """A revision may not rewrite work that is finished or already has hours. A new milestone may be added only when
    every milestone before it is completed and reported to Finance by e-mail."""
    out, kept, added = [], {}, []
    current = {m.name.casefold(): m for m in p.milestones.filter(active=True)}
    for name, rows in baseline_groups(b).items():
        m = rows[0].milestone or current.get(name.casefold())
        if m:
            kept[m.pk] = rows
        else:
            added.append(name)
    if added and p.stage == Stage.EXECUTION:
        for m in sorted(current.values(), key=lambda m: (m.order, m.pk)):
            if not m.done:
                out.append(f'"{added[0]}" can be added only after "{m.name}" is completed and reported to Finance.')
            elif not reported_to_finance(m):
                out.append(f'"{added[0]}" can be added only after "{m.name}" is reported to Finance. '
                           f'Use "Send to Finance" on "{m.name}" in the Execution tab.')
    for m in current.values():
        if m.pk not in kept:
            if m.done or m.entries.filter(hours__gt=0).exists():
                out.append(f'"{m.name}" is completed or has recorded hours, so it cannot be removed.')
        elif m.done:
            now = sorted((a.role, a.user_id, a.hours) for a in m.allocations.all())
            merged = {}  # allocations hold one total per person and role, across the deliverables
            for r in kept[m.pk]:
                merged[(r.role, r.user_id or 0)] = merged.get((r.role, r.user_id or 0), 0) + (r.hours or 0)
            new = sorted((role, uid, h) for (role, uid), h in merged.items())
            if now != new:
                out.append(f'"{m.name}" is completed, so its hours cannot change.')
    return out


@transaction.atomic
def submit_baseline(user, project, reason=''):
    p = locked(user, project, 'baseline.edit', Stage.BASELINE, Stage.EXECUTION)
    b = p.baselines.filter(status='DRAFT').first()
    if not b:
        raise RuleError('There is no draft baseline to submit.')
    rows = list(b.lines.all())
    problems = L.gaps(rows) + [f'{r.milestone_name}, {r.role}: choose a person.' for r in rows if not r.user_id]
    problems += addition_problems(p, b) if b.is_addition else revision_conflicts(p, b)
    reason = (reason or '').strip()  # optional: the screen no longer asks for it
    if problems:
        raise RuleError(*problems)
    b.reason = reason or b.reason
    attached = DocumentVersion.objects.filter(document__project=p, document__kind='BASELINE').order_by('-uploaded_at', '-id').first()
    if attached:
        b.document = attached  # the version keeps a link to the latest attached Baseline & Kick-off Pack
    b.status, b.submitted_by, b.submitted_at = 'SUBMITTED', user, timezone.now()
    b.save()
    if b.is_addition:
        names = ', '.join(b.names)
        record(user, 'baseline_submitted', f'Submitted milestone addition: {names}', new={'hours': b.total}, project=p)
        queue('baseline_submitted', p, f'New milestone waiting for approval: {names} ({p.name})',
              [f'{p.name} asks to add: {names}.', f'Hours of the new milestone{"s" if len(b.names) > 1 else ""}: {F(b.total)}',
               'The completed milestones are not changed.'])
        return
    record(user, 'baseline_submitted', f'Submitted baseline version {b.version}', new={'hours': b.total}, reason=b.reason, project=p)
    queue('baseline_submitted', p, f'Baseline waiting for approval: {p.name}',
          [f'Baseline version {b.version} of {p.name} is waiting for your decision.', f'Total hours: {F(b.total)}', f'Reason: {b.reason}'])


def may_approve(user, p):
    """The project's own technical manager approves its baselines; Admin and the Deputy GM (full access) may too."""
    return user.has('baseline.approve') and (user.pk == p.technical_manager_id
                                              or user.roles.filter(code__in=('admin', 'deputy_gm')).exists())


@transaction.atomic
def decide_baseline(user, project, approve, note=''):
    p = locked(user, project, 'baseline.approve', Stage.BASELINE, Stage.EXECUTION)
    if not may_approve(user, p):
        raise AccessDenied("Only the project's technical manager approves the baseline.")
    b = p.baselines.filter(status='SUBMITTED').first()
    if not b:
        raise RuleError('No baseline is waiting for a decision.')
    if user.pk in (b.submitted_by_id, b.created_by_id):
        raise RuleError('You prepared this baseline, so another person must decide on it.')
    if not approve:
        note = need_text(note, 'Write why the baseline is rejected.')
    elif conflicts := (addition_problems(p, b) if b.is_addition else revision_conflicts(p, b)):
        raise RuleError(*conflicts)
    b.decided_by, b.decided_at, b.decision_note = user, timezone.now(), (note or '').strip()
    if b.is_addition:
        names = ', '.join(b.names)
        if not approve:
            b.status = 'REJECTED'
            b.save()
            record(user, 'baseline_rejected', f'Rejected milestone addition: {names}', reason=note, project=p)
            queue('baseline_rejected', p, f'New milestone rejected: {names} ({p.name})', [f'Adding {names} was rejected.', f'Reason: {note}'])
            return
        base = p.baselines.get(status='APPROVED')
        start = max((r.order for r in base.lines.all()), default=0)
        for r in list(b.lines.all()):  # the new milestones join the baseline in force; nothing else changes
            r.pk, r.id, r.baseline, r.order = None, None, base, start + r.order
            r._state.adding = True
            r.save()
        b.status = 'ADDED'
        b.save()
        apply_baseline(p, base)
        record(user, 'baseline_approved', f'Approved milestone addition: {names}', old={'hours': base.total - b.total},
               new={'added': names, 'hours': b.total}, project=p)
        queue('baseline_approved', p, f'New milestone approved: {names} ({p.name})',
              [f'{names} {"is" if len(b.names) == 1 else "are"} added to {p.name}, with {F(b.total)} hours.'])
        return
    if not approve:
        b.status = 'REJECTED'
        b.save()
        record(user, 'baseline_rejected', f'Rejected baseline version {b.version}', reason=note, project=p)
        queue('baseline_rejected', p, f'Baseline rejected: {p.name}', [f'Baseline version {b.version} was rejected.', f'Reason: {note}'])
        return
    prev = p.baselines.filter(status='APPROVED').first()
    if prev:
        prev.status = 'SUPERSEDED'
        prev.save()
    b.status = 'APPROVED'
    b.save()
    apply_baseline(p, b)
    record(user, 'baseline_approved', f'Approved baseline version {b.version}',
           old={'version': prev.version, 'hours': prev.total} if prev else None, new={'version': b.version, 'hours': b.total},
           reason=b.reason, project=p)
    if p.stage == Stage.BASELINE:
        move(user, p, Stage.EXECUTION, 'Execution started')
        add_to_step(p, ['', f'Baseline version {b.version} is now in force and execution has started.'])
    else:
        queue('baseline_approved', p, f'Baseline approved: {p.name}', [f'Baseline version {b.version} of {p.name} is now in force.'])


def deliverable_spans(rows):
    """[(name, start, due)] of a milestone's baseline lines, in order."""
    out = {}
    for r in rows:
        if r.deliverable:
            start, due = out.get(r.deliverable, (None, None))
            out[r.deliverable] = (min(x for x in (start, r.start) if x) if start or r.start else None,
                                  max(x for x in (due, r.due) if x) if due or r.due else None)
    return [(n, s, d) for n, (s, d) in out.items()]


def refresh_progress(m):
    """A delivered deliverable counts its hours: hours spent / hours planned (at most 100%), so one delivered with
    hours still remaining has not earned its full share. Without planned hours a delivered one counts 100%;
    one not delivered counts 0. A completed milestone stays at 100%."""
    items = list(m.deliverables.all())
    if not items or m.done:
        return
    approved = m.project.baselines.filter(status='APPROVED').first()
    planned = {}
    for r in (approved.lines.all() if approved else []):
        if r.milestone_id == m.pk or (r.milestone_id is None and r.milestone_name.casefold() == m.name.casefold()):
            key = (r.deliverable or '').casefold()
            planned[key] = planned.get(key, 0) + (r.hours or 0)
    spent = dict(m.entries.filter(deliverable__isnull=False).values_list('deliverable').annotate(s=Sum('hours')).values_list('deliverable', 's'))
    for d in items:
        plan = planned.get(d.name.casefold(), 0)
        if not d.done:
            value = 0
        elif plan:
            value = int(min(Decimal(100), Decimal(spent.get(d.pk) or 0) * 100 / Decimal(plan)).quantize(Decimal(1), ROUND_HALF_UP))
        else:
            value = 100
        if value != d.progress:
            d.progress = value
            d.save(update_fields=['progress'])
    m.progress = progress_of(m)[0]
    m.save(update_fields=['progress'])


def sync_deliverables(m, items):
    """The milestone's deliverables follow the baseline; one kept by name keeps its progress.
    items: names, or (name, start, due)."""
    old = {d.name.casefold(): d for d in m.deliverables.all()}
    keep = []
    for i, item in enumerate(items, 1):
        name, start, due = (item, None, None) if isinstance(item, str) else item
        d = old.pop(name.casefold(), None) or Deliverable(milestone=m, name=name)
        d.order, d.name, d.start, d.due = i, name, start, due
        if m.done and not d.done:
            d.done, d.progress, d.done_on = True, 100, m.completed_on
        d.save()
        keep.append(d.pk)
    m.deliverables.exclude(pk__in=keep).delete()
    refresh_progress(m)


def apply_baseline(p, b):
    current = {m.name.casefold(): m for m in p.milestones.filter(active=True)}
    used = set()
    for i, (name, rows) in enumerate(baseline_groups(b).items(), 1):
        r = rows[0]
        m = r.milestone or current.get(name.casefold()) or Milestone(project=p)
        starts, dues = [x.start for x in rows if x.start], [x.due for x in rows if x.due]
        m.order, m.name = i, name
        m.start, m.due = (min(starts) if starts else r.start), (max(dues) if dues else r.due)  # from its deliverables
        m.deliverable = '; '.join(L.deliverables(rows))[:300]
        m.save()
        used.add(m.pk)
        sync_deliverables(m, deliverable_spans(rows))
        m.allocations.all().delete()
        merged = {}  # one person in one role on several deliverables: one allocation with all their hours
        for x in rows:
            a = merged.setdefault((x.role, x.user_id), Allocation(milestone=m, role=x.role, user=x.user, hours=0))
            a.hours += x.hours or 0
        Allocation.objects.bulk_create(merged.values())
        for x in rows:
            Membership.objects.get_or_create(project=p, user=x.user)
    p.milestones.filter(active=True).exclude(pk__in=used).update(active=False)


@transaction.atomic
def start_revision(user, project):
    p = locked(user, project, 'baseline.edit', Stage.BASELINE, Stage.EXECUTION)
    if p.baselines.filter(status__in=Baseline.OPEN).exists():
        raise RuleError('A baseline version or milestone addition is already open. Finish it first.')
    base = p.baselines.filter(status='REJECTED').first() if p.stage == Stage.BASELINE else p.baselines.get(status='APPROVED')
    b = Baseline.objects.create(project=p, version=next_version(p.baselines), created_by=user,
                                reason=base.reason if p.stage == Stage.BASELINE else '', extra=base.extra)
    for r in list(base.lines.all()):
        if r.milestone_id is None and p.stage == Stage.EXECUTION:
            r.milestone = p.milestones.filter(active=True, name=r.milestone_name).first()
        r.pk, r.id, r.baseline = None, None, b
        r._state.adding = True
        r.save()
    record(user, 'baseline_started', f'Started baseline version {b.version}', project=p)
    return b


# ---------------------------------------------------------------- execution
def get_milestone(p, pk):
    m = p.milestones.select_for_update().filter(pk=pk, active=True).first()
    if not m:
        raise RuleError('This milestone does not belong to the project.')
    return m


def waiting_for(m):
    """Milestones run in order: the earlier milestone that is not completed yet (completing it e-mails Finance), or None."""
    return (m.project.milestones.filter(active=True, order__lt=m.order).exclude(status='COMPLETED')
            .order_by('order', 'id').first())


def check_order(m):
    prev = waiting_for(m)
    if prev:
        raise RuleError(f'"{m.name}" cannot start until "{prev.name}" is completed and reported to Finance.')


@transaction.atomic
def update_milestone(user, project, pk, status, progress=None, delivered=None):
    """Status, and which deliverables are delivered (delivered: the ids of the delivered ones; None leaves them as they are).
    Each delivered deliverable adds its weight (100 / the number of deliverables) to the milestone's progress;
    progress is typed only for a milestone without deliverables."""
    p = locked(user, project, 'milestone.update', Stage.EXECUTION)
    m = get_milestone(p, pk)
    if m.done:
        raise RuleError('The milestone is completed. Reopen it first.')
    if status not in ('NOT_STARTED', 'IN_PROGRESS', 'ON_HOLD'):
        raise RuleError('Use "Complete" to finish a milestone.')
    check_order(m)
    items = list(m.deliverables.all())
    old = {'status': m.get_status_display(), 'progress': m.progress, 'delivered': [d.name for d in items if d.done]}
    if items:
        if delivered is not None:
            chosen, today = {str(x) for x in delivered}, timezone.localdate()
            for d in items:
                now = str(d.pk) in chosen
                if now != d.done:
                    d.done, d.done_on = now, today if now else None
                    d.save()
        refresh_progress(m)
        value = m.progress
        if value and status == 'NOT_STARTED':
            status = 'IN_PROGRESS'  # something is delivered, so it has started
    else:
        problems = []
        value = L.number(progress, 'Progress', problems, 100)
        if problems:
            raise RuleError('Progress must be between 0 and 100.')
        value = int(value or 0)
        if status == 'NOT_STARTED' and value:
            raise RuleError('A milestone that has not started cannot have progress.')
    m.status, m.progress = status, value
    m.save()
    record(user, 'milestone_updated', f'Updated milestone: {m.name}', old=old,
           new={'status': m.get_status_display(), 'progress': m.progress, 'delivered': [d.name for d in items if d.done]},
           project=p, milestone=m)


@transaction.atomic
def complete_milestone(user, project, pk, day, note=''):
    p = locked(user, project, 'milestone.update', Stage.EXECUTION)
    m = get_milestone(p, pk)
    if m.done:
        raise RuleError('The milestone is already completed.')
    check_order(m)
    if p.baselines.filter(status='SUBMITTED').exists():
        raise RuleError('A baseline change is waiting for approval. Decide on it before completing milestones.')
    if not m.entries.filter(hours__gt=0).exists():
        raise RuleError(f'No working hours are recorded on "{m.name}". The team must record their hours in My Hours before it can be completed.')
    day = past_date(day, 'Completion date')
    old = {'status': m.get_status_display(), 'progress': m.progress}
    m.status, m.progress, m.completed_on, m.completion_note = 'COMPLETED', 100, day, (note or '').strip()
    m.save()
    m.deliverables.filter(done=False).update(done=True, progress=100, done_on=day)  # a completed milestone has delivered everything
    record(user, 'milestone_completed', f'Completed milestone: {m.name}', old=old,
           new={'status': 'Completed', 'progress': 100, 'date': day}, reason=m.completion_note, project=p, milestone=m)
    fig = for_project(p)
    done = sum(x.m.done for x in fig.milestones)
    queue('milestone_completed', p, f'Milestone completed: {m.name} ({p.name})', [
        f'Project: {p.name} ({p.code})', f'Milestone: {m.name}', f'Completed on: {day:%d %b %Y}',
        f'Delivered: {m.deliverable or "not specified"}', *([f'Details: {m.completion_note}'] if m.completion_note else []),
        f'Overall progress: {fig.progress}% ({done} of {len(fig.milestones)} milestones completed)'], milestone=m)


@transaction.atomic
def save_change_request(user, project, text):
    """The Change Request free text of the Execution step."""
    p = locked(user, project, 'milestone.update', Stage.EXECUTION)
    text = (text or '').strip()
    if len(text) > 5000:
        raise RuleError('The Change Request can hold at most 5000 characters.')
    if text == p.change_request:
        return p
    old, p.change_request = p.change_request, text
    p.save(update_fields=['change_request'])
    record(user, 'change_request_saved', 'Saved the Change Request', old={'text': old} if old else None, new={'text': text}, project=p)
    return p


@transaction.atomic
def report_to_finance(user, project, pk):
    """Send a completed milestone's completion e-mail to Finance (when it did not reach anyone in Finance)."""
    p = locked(user, project, 'milestone.update', Stage.EXECUTION)
    m = get_milestone(p, pk)
    if not m.done:
        raise RuleError('Complete the milestone first.')
    if reported_to_finance(m):
        raise RuleError(f'"{m.name}" was already reported to Finance.')
    people = finance_users(p)
    if not people:
        raise RuleError('There is no active Finance user with an e-mail address. Add one in Users & Roles first.')
    items = [d.name for d in m.deliverables.all()] or [m.deliverable or 'not specified']
    queue_to('milestone_completed', p, f'Milestone completed: {m.name} ({p.name})', [
        f'Project: {p.name} ({p.code})', f'Milestone: {m.name}', f'Completed on: {m.completed_on:%d %b %Y}',
        f'Delivered: {"; ".join(items)}', *([f'Details: {m.completion_note}'] if m.completion_note else [])],
        [u.email for u in people], milestone=m, label='Milestone completed (sent to Finance)')
    record(user, 'milestone_reported', f'Reported milestone to Finance: {m.name}', new={'to': [u.email for u in people]},
           project=p, milestone=m)


@transaction.atomic
def reopen_milestone(user, project, pk, reason):
    p = locked(user, project, 'milestone.update', Stage.EXECUTION)
    m = get_milestone(p, pk)
    if not m.done:
        raise RuleError('Only a completed milestone can be reopened.')
    reason = need_text(reason, 'Write why the milestone is reopened.')
    old = {'status': 'Completed', 'date': m.completed_on}
    worked = progress_of(m)  # the deliverables stay ticked; untick the ones that need work again
    m.status, m.progress, m.completed_on = 'IN_PROGRESS', worked[0] if worked else 90, None
    m.save()
    refresh_progress(m)
    record(user, 'milestone_reopened', f'Reopened milestone: {m.name}', old=old, new={'status': 'In Progress', 'progress': m.progress},
           reason=reason, project=p, milestone=m)


@transaction.atomic
def save_hours(user, cells, description='', reason='', change_request=None):
    """cells: {(milestone id, deliverable id or None, role, date): typed text}; (milestone id, role, date) is also accepted.
    change_request: the Yes/No on My Hours; None means Yes when a reason is given.
    Saves everything or nothing. Returns the number of changes."""
    if not user.has('hours.log'):
        raise AccessDenied('Your role does not record hours.')
    User.objects.select_for_update().get(pk=user.pk)  # one save at a time per person, so the daily limit holds
    today, problems, plan = timezone.localdate(), [], []
    limit = Settings.get().max_daily_hours
    for key, text in cells.items():
        mid, did, role, day = key if len(key) == 4 else (key[0], None, key[1], key[2])
        value = L.number(text, f'{day:%a %d %b}', problems, 24) or Decimal(0)
        old = HourEntry.objects.filter(milestone=mid, deliverable=did, user=user, role=role, date=day).first()
        if value != (old.hours if old else 0):
            plan.append((mid, did, role, day, value, old))
    description, reason = (description or '').strip(), (reason or '').strip()
    if change_request is None:
        change_request = bool(reason)
    if not change_request:
        description = reason = ''  # these belong to a change request only
    if plan and change_request:
        if not description:
            problems.append('Change request: write the description.')
        if not reason:
            problems.append('Change request: write the reason for the change.')
    elif any(old and old.hours for *_, old in plan):
        problems.append('You changed hours that were already saved. Choose "Change request: Yes" and write the description and the reason.')
    milestones, deliverables = {}, {}
    for mid, did, role, day, value, old in plan:
        if mid not in milestones:
            m = Milestone.objects.select_related('project').filter(pk=mid, active=True).first()
            if not m or not m.allocations.filter(user=user).exists():
                raise AccessDenied('You can record hours only on milestones assigned to you.')
            p = Project.objects.select_for_update().get(pk=m.project_id)
            if p.stage != Stage.EXECUTION or p.status != Project.Status.ACTIVE:
                problems.append(f'{p.name} is not in execution, so hours are locked.')
            elif m.done:
                problems.append(f'"{m.name}" is completed, so its hours are locked.')
            elif m.status == 'ON_HOLD':
                problems.append(f'"{m.name}" is on hold.')
            elif waiting_for(m):
                problems.append(f'"{m.name}" cannot start until "{waiting_for(m).name}" is completed and reported to Finance.')
            milestones[mid] = m
        m = milestones[mid]
        if not m.allocations.filter(user=user, role=role).exists() and not old:
            raise AccessDenied('This role is not assigned to you on the milestone.')
        if did and did not in deliverables:
            deliverables[did] = m.deliverables.filter(pk=did).first()
            if not deliverables[did]:
                raise AccessDenied('This deliverable does not belong to the milestone.')
        if day > today:
            problems.append(f'{day:%a %d %b}: hours cannot be recorded for a future date.')
        if m.project.decision_date and day < m.project.decision_date:
            problems.append(f'{day:%a %d %b}: this is before {m.project.name} was awarded.')
    for day in sorted({x[3] for x in plan}):
        saved = HourEntry.objects.filter(user=user, date=day).aggregate(s=Sum('hours'))['s'] or 0
        total = saved + sum(v - (o.hours if o else 0) for _, _, _, d, v, o in plan if d == day)
        if total > limit:
            problems.append(f'{day:%a %d %b}: {F(total)} hours in total, but a day can hold {F(limit)}.')
    if problems:
        raise RuleError(*dict.fromkeys(problems))
    changed = []  # (milestone, deliverable, role, day, hours before, hours now) for the change-request e-mail
    for mid, did, role, day, value, old in plan:
        m, before = milestones[mid], old.hours if old else None
        changed.append((m, deliverables.get(did), role, day, before or 0, value))
        e = old or HourEntry(milestone=m, deliverable=deliverables.get(did), user=user, role=role, date=day)
        e.hours = value
        if change_request:
            e.description, e.change_request = description[:300], True
        e.save()
        record(user, 'hours_changed' if old else 'hours_recorded', f'{"Changed" if old else "Recorded"} working hours: {m.name}',
               old={'hours': before} if old else None,
               new={'hours': value, 'date': day, 'role': role, **({'deliverable': deliverables[did].name} if did else {}),
                    **({'change request': description} if change_request else {})},
               reason=reason, project=m.project, milestone=m)
        if m.status == 'NOT_STARTED' and value:
            m.status = 'IN_PROGRESS'
            m.save()
            record(user, 'milestone_updated', f'Started milestone: {m.name}', old={'status': 'Not Started'},
                   new={'status': 'In Progress'}, project=m.project, milestone=m)
    for m in milestones.values():
        refresh_progress(m)  # delivered deliverables earn their share by the hours spent
    if change_request and plan:
        tell_hours_change(user, changed, description, reason)
    return len(plan)


def tell_hours_change(user, changed, description, reason):
    """One e-mail per project: who changed which hours, with the description and the reason of the change request."""
    by_project = {}
    for item in changed:
        by_project.setdefault(item[0].project, []).append(item)
    for p, items in by_project.items():
        lines = [f'Project: {p.name} ({p.code})', f'Changed by: {user}{f", {user.title}" if user.title else ""}',
                 f'Description: {description}', f'Reason for change: {reason}', '', 'Hours:']
        for m, d, role, day, before, value in items:
            what = m.name + (f' / {d.name}' if d else '')
            lines.append(f'- {day:%a %d %b %Y}, {what}, {role}: {F(before)} -> {F(value)} h')
        new_action(p)  # its own e-mail, never merged into an earlier step e-mail
        queue('hours_change_request', p, f'Change request in My Hours: {p.name}', lines)


# ---------------------------------------------------------------- closeout
@transaction.atomic
def start_closeout(user, project):
    p = locked(user, project, 'closeout.start', Stage.EXECUTION)
    active = p.milestones.filter(active=True)
    left = [m.name for m in active if not m.done]
    if left or not active:
        raise RuleError('All milestones must be completed first. Still open: ' + ', '.join(left or ['no milestones exist']) + '.')
    if p.baselines.filter(status__in=Baseline.OPEN).exists():
        raise RuleError('A baseline change is still open. Approve or reject it first.')
    Closeout.objects.create(project=p, started_by=user)
    move(user, p, Stage.CLOSEOUT, 'Moved the project to Closeout')
    for event, team in (('closeout_technical', 'technical'), ('closeout_financial', 'financial')):
        queue(event, p, f'Closeout started: {p.name}', [f'All milestones of {p.name} ({p.code}) are completed.',
                                                       f'Please complete the {team} closeout.'])


def ticked(items, ticks):
    left = [text for key, text in items if key not in ticks]
    if left:
        raise RuleError('Confirm every point first: ' + ', '.join(left) + '.')


@transaction.atomic
def close_technical(user, project, ticks, note=''):
    p = locked(user, project, 'closeout.technical', Stage.CLOSEOUT)
    c = Closeout.objects.select_for_update().get(project=p)
    if c.technical_at:
        raise RuleError('The technical closeout is already complete.')
    ticked(TECHNICAL, ticks)
    c.technical_by, c.technical_at, c.technical_note = user, timezone.now(), (note or '').strip()
    c.save()
    record(user, 'closeout_technical', 'Completed the technical closeout', reason=c.technical_note, project=p)


@transaction.atomic
def close_financial(user, project, ticks, status):
    p = locked(user, project, 'closeout.financial', Stage.CLOSEOUT)
    c = Closeout.objects.select_for_update().get(project=p)
    if c.financial_at:
        raise RuleError('The financial closeout is already complete.')
    ticked(FINANCIAL, ticks)
    status = need_text(status, 'Write the final financial status.')
    c.financial_by, c.financial_at, c.financial_status = user, timezone.now(), status[:200]
    c.save()
    record(user, 'closeout_financial', 'Completed the financial closeout', project=p)
    record(user, 'final_cost', 'Final financial status', has_money=True, project=p,
           new={'approved': p.approved_amount, 'status': c.financial_status})


@transaction.atomic
def close_project(user, project):
    p = locked(user, project, 'project.close', Stage.CLOSEOUT)
    enforce(p)
    p.closed_at = timezone.now()
    move(user, p, Stage.CLOSED, 'Closed the project')
    add_to_step(p, ['', f'{p.name} ({p.code}) is closed. Its records are read-only.'])


@transaction.atomic
def set_status(user, project, status, reason):
    p = locked(user, project, 'project.hold', *range(Stage.CLOSED), held=True)
    reason = need_text(reason, 'Write the reason.')
    allowed = {'ACTIVE': ('ON_HOLD', 'TERMINATED'), 'ON_HOLD': ('ACTIVE', 'TERMINATED')}[p.status]
    if status not in allowed:
        raise RuleError('This change of status is not possible.')
    old = p.get_status_display()
    p.status, p.status_reason = status, reason if status != 'ACTIVE' else ''
    p.save()
    record(user, 'status_changed', f'Project status: {p.get_status_display()}', old={'status': old},
           new={'status': p.get_status_display()}, reason=reason, project=p)


# ---------------------------------------------------------------- money
@transaction.atomic
def add_cost(user, project, label, amount, day):
    p = locked(user, project, 'finance.edit', Stage.BASELINE, Stage.EXECUTION, Stage.CLOSEOUT)
    if p.stage == Stage.CLOSEOUT and p.closeout.financial_at:
        raise RuleError('The financial closeout is complete, so costs are locked.')
    problems = []
    value = L.number(amount, 'Amount', problems)
    if problems or not value:
        raise RuleError(*(problems or ['Write the amount.']))
    c = OtherCost.objects.create(project=p, label=need_text(label, 'Write what the cost is for.')[:150], amount=value,
                                 date=past_date(day, 'Cost date'), created_by=user)
    record(user, 'cost_added', f'Added a cost: {c.label}', new={'amount': value, 'date': c.date}, project=p, has_money=True)
