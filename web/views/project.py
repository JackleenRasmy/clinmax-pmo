from decimal import Decimal

from django.contrib import messages
from django.db.models import Sum
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import Department, User
from closeout.models import FINANCIAL, TECHNICAL
from core.errors import RuleError
from core.models import AuditEvent
from documents import storage
from documents.models import Document
from execution.metrics import for_project
from execution.models import HourEntry
from planning import lines as L
from projects import workflow as W
from projects.access import may_act
from projects.models import TEAM, Project, Stage

from .. import route
from .base import act, project_for, report

PERMS = ['intake.edit', 'intake.submit', 'team.assign', 'plan.edit', 'plan.approve', 'proposal.edit', 'proposal.decide', 'proposal.approve',
         'baseline.edit', 'baseline.approve', 'milestone.update', 'closeout.start', 'closeout.technical',
         'closeout.financial', 'project.close', 'project.hold', 'finance.edit']
INTAKE = [('interaction_date', 'Date'), ('client', 'Client'), ('client_rep', 'Client representative'),
          ('contact_phone', 'Client phone'), ('contact_email', 'Client e-mail')]
RFB = [('scope', 'Scope'), ('department', 'Department'), ('deliverables', 'Deliverable'), ('requirements', 'Requirements'),
       ('rfb_due', 'Due date'), ('notes', 'Notes')]
FIELDS = [k for k, _ in INTAKE + RFB if k != 'department'] + ['rfb_requested']


def now_with(p):
    if p.stage == Stage.TECHNICAL and p.plans.filter(status='SUBMITTED').exists():
        return 'Deputy GM'
    if p.stage == Stage.PROPOSAL and p.proposal_review == 'WAITING':
        return 'BD Director'
    return TEAM[p.stage]


def line_groups(lines, u):
    """Baseline lines per milestone, for the read-only tables: [{name, hours, rows: [{r, who, first}]}]."""
    groups, last = [], None
    for r in lines:
        if not groups or groups[-1]['name'] != r.milestone_name:
            groups.append({'name': r.milestone_name, 'hours': Decimal(0), 'rows': []})
            last = None
        g = groups[-1]
        g['hours'] += r.hours or 0
        g['rows'].append({'r': r, 'who': r.user.label_for(u) if r.user else '–', 'first': r.deliverable != last})
        last = r.deliverable
    return groups


def line_rows(lines):
    """Saved lines -> rows the editor shows; the milestone name is shown once per group."""
    out, last, last_deliverable = [], None, None
    for r in lines:
        first = r.milestone_name != last
        new_deliverable = first or r.deliverable != last_deliverable
        out.append({'mid': getattr(r, 'milestone_id', '') or '', 'milestone': r.milestone_name if first else '',
                    'start': r.start.isoformat() if new_deliverable and r.start else '', 'due': r.due.isoformat() if new_deliverable and r.due else '',
                    'weeks': str(getattr(r, 'weeks', '') or '') if new_deliverable else '', 'first': first,
                    'deliverable': r.deliverable if new_deliverable else '', 'role': r.role, 'hours': L.F(r.hours) if r.hours is not None else '',
                    'user': str(getattr(r, 'user_id', '') or ''), 'source': r.source})
        last, last_deliverable = r.milestone_name, r.deliverable
    return out


STANDARD_ROLES = ['Biostatistician', 'Data Entry', 'Data Manager', 'Data Scientist', 'IT Administrator', 'Medical Reviewer',
                  'Medical Writer', 'Project Manager']


def role_choices():
    """Suggestions for the Role box: standard roles, users' job titles and every role used before."""
    from baseline.models import BaselineLine
    from planning.models import PlanLine
    found = set(STANDARD_ROLES)
    found |= set(User.objects.filter(is_active=True).exclude(title='').values_list('title', flat=True))
    for model in (PlanLine, BaselineLine):
        found |= set(model.objects.values_list('role', flat=True).distinct())
    unique = {}
    for r in found:
        r = ' '.join(r.split())
        if r:
            unique.setdefault(r.casefold(), r)
    return sorted(unique.values(), key=str.casefold)


def history(p, viewer):
    q = AuditEvent.objects.filter(project=p).select_related('user')
    if not viewer.has('finance.view'):
        q = q.filter(has_money=False)
    return [{'e': e, 'who': e.user.label_for(viewer) if e.user else 'System'} for e in q[:300]]


def page(request, p, tab=None, override=None):
    u = request.user
    if tab is None:
        tab = request.GET.get('tab', p.stage)
    if tab not in ('files', 'hist'):
        try:
            tab = min(int(tab), p.stage)
        except (TypeError, ValueError):
            tab = p.stage
        if tab == Stage.PLAN_CHECK:  # no Plan Check step any more: its old links open the Proposal
            tab = Stage.PROPOSAL if p.stage >= Stage.PROPOSAL else Stage.TECHNICAL
    fig = for_project(p)
    can = {k.replace('.', '_'): may_act(u, p, k) for k in PERMS}
    money = u.has('finance.view')
    ctx = {'p': p, 'tab': tab, 'fig': fig, 'cells': route.cells(p, fig, tab if isinstance(tab, int) else None),
           'checks': W.checks(p) if p.status != Project.Status.NOT_AWARDED else [],
           'pending': p.baselines.filter(status__in=('DRAFT', 'SUBMITTED')).first() if p.stage >= Stage.BASELINE else None,
           'now_with': now_with(p), 'can': can, 'money': money, 'stages': route.NAMES, 'today': timezone.localdate(),
           'open': p.status == Project.Status.ACTIVE and p.stage < Stage.CLOSED, 'next_name': route.NAMES[route.next_stage(p.stage)] if route.next_stage(p.stage) is not None else ''}
    if tab == 'files':
        docs = Document.objects.filter(project=p).prefetch_related('versions__uploaded_by')
        ctx['docs'] = [d for d in docs if money or not d.has_money]
    elif tab == 'hist':
        ctx['events'] = history(p, u)
    elif tab == 0:
        ctx['intake'] = [(k, label, getattr(p, k)) for k, label in INTAKE]
        ctx['rfb'] = [(k, label, p.department if k == 'department' else getattr(p, k)) for k, label in RFB]
        ctx['departments'] = Department.objects.all()
        ctx['attachments'] = [x for d in Document.objects.filter(project=p, kind='INTAKE').prefetch_related('versions__uploaded_by')
                              for x in d.versions.all()]
    if tab in (1, 5):
        ctx['role_choices'] = role_choices()
    if tab == 1:
        plans = list(p.plans.prefetch_related('lines'))
        draft = next((x for x in plans if x.status == 'DRAFT'), None)
        ctx['waiting_plan'] = next((x for x in plans if x.status == 'SUBMITTED'), None)
        shown = draft or next((x for x in plans if x.status in ('SUBMITTED', 'ACCEPTED')), None) or (plans[0] if plans else None)
        ctx.update(plans=plans, plan=shown, draft=draft,
                   rows=override if override is not None else line_rows(shown.lines.all() if shown else []),
                   managers=[x for x in User.objects.filter(is_active=True) if x.has('plan.edit')],
                   people=User.objects.filter(is_active=True).order_by('full_name'),
                   members={m.user_id for m in p.memberships.all()},
                   attachments=[v for d in Document.objects.filter(project=p, kind='PLAN').prefetch_related('versions__uploaded_by')
                                for v in d.versions.all()])
    elif tab == 3:
        ctx['proposals'] = list(p.proposals.prefetch_related('lines')) if money else []
        ctx['plan'] = p.plans.filter(status='ACCEPTED').prefetch_related('lines').first()
        roles = {}
        for line in (ctx['plan'].lines.all() if ctx['plan'] else []):  # a proposal is priced per role: one line per role
            roles[line.role] = roles.get(line.role, 0) + (line.hours or 0)
        ctx['plan_roles'] = [(r, L.F(h)) for r, h in roles.items()]
        ctx['can_upload_proposal'] = bool(money and can['proposal_edit'] and p.status == Project.Status.ACTIVE
                                          and Stage.PROPOSAL <= p.stage <= Stage.AWARD)
        ctx['attachments'] = [v for d in Document.objects.filter(project=p, kind='PROPOSAL').prefetch_related('versions__uploaded_by')
                              for v in d.versions.all()] if money else []
    elif tab == 4:
        ctx['proposal'] = p.proposals.first()
        ctx['attachments'] = [v for d in Document.objects.filter(project=p, kind='AWARD').prefetch_related('versions__uploaded_by')
                              for v in d.versions.all()] if money else []
    elif tab == 5:
        versions = list(p.baselines.select_related('created_by', 'submitted_by', 'decided_by').prefetch_related('lines__user'))
        approved = next((b for b in versions if b.status == 'APPROVED'), None)
        opened = next((b for b in versions if b.status in ('DRAFT', 'SUBMITTED')), None)
        people = User.objects.filter(is_active=True).order_by('full_name')
        ctx['add_why'] = W.earlier_open(p) if p.stage == Stage.EXECUTION and approved and not opened else ''
        ctx.update(versions=[{'b': b, 'by': b.created_by.label_for(u), 'decided': b.decided_by.label_for(u) if b.decided_by else ''}
                             for b in versions], approved=approved, opened=opened,
                   approved_rows=[{'r': r, 'who': r.user.label_for(u) if r.user else '–'} for r in approved.lines.all()] if approved else [],
                   approved_groups=line_groups(approved.lines.all(), u) if approved else [],
                   opened_groups=line_groups(opened.lines.all(), u) if opened else [],
                   rows=override if override is not None else line_rows(opened.lines.all() if opened else []),
                   people=[(x.pk, x.label_for(u)) for x in people],
                   differ=W.hours_differ(p, opened) if opened else '',
                   attachments=[x for d in Document.objects.filter(project=p, kind='BASELINE').prefetch_related('versions__uploaded_by')
                                for x in d.versions.all()],
                   can_attach=bool(opened and opened.status == 'DRAFT' and can['baseline_edit'] and p.status == Project.Status.ACTIVE),
                   prepared=bool(opened and u.pk in (opened.submitted_by_id, opened.created_by_id)),
                   can_decide=opened and opened.status == 'SUBMITTED' and can['baseline_approve'] and W.may_approve(u, p)
                   and u.pk not in (opened.submitted_by_id, opened.created_by_id))
    elif tab == 6:
        # Each deliverable is one row with its roles, people and planned hours from the approved baseline.
        approved = p.baselines.filter(status='APPROVED').first()
        work = {}
        for r in (approved.lines.select_related('user') if approved else []):
            work.setdefault((r.milestone_name, r.deliverable), []).append(r)
        spent = dict(HourEntry.objects.filter(milestone__project=p, deliverable__isnull=False).values_list('deliverable')
                     .annotate(s=Sum('hours')).values_list('deliverable', 's'))
        ctx['ms'], open_before = [], None  # milestones run in order: one waits until the earlier ones are completed
        for f in sorted(fig.milestones, key=lambda f: (f.m.order, f.m.pk)):
            items = list(f.m.deliverables.all())
            weight = Decimal(100) / len(items) if items else 0
            rows = [{'d': d, 'share': L.F(round(weight * d.progress / 100, 2)),
                     'who': [{'role': r.role, 'who': r.user.label_for(u) if r.user else '–', 'hours': r.hours}
                             for r in work.get((f.m.name, d.name), [])],
                     'planned': sum((r.hours or 0 for r in work.get((f.m.name, d.name), [])), Decimal(0)),
                     'spent': spent.get(d.pk, 0)} for d in items]
            for row in rows:
                row['remaining'] = row['planned'] - row['spent']
            waiting, open_before = open_before, open_before or (None if f.m.done else f.m)
            ctx['ms'].append({'f': f, 'items': rows, 'waiting': waiting, 'reported': f.m.done and bool(W.reported_to_finance(f.m)), 'weight': L.F(round(weight, 2)) if items else '',
                              'lines': [{'l': x, 'who': x.user.label_for(u)} for x in f.lines]})
        ctx['scale'] = max([max(f.planned, f.actual, f.forecast) for f in fig.milestones] or [1])
        ctx['risky'] = [f for f in fig.milestones if f.at_risk or (f.over and not f.m.done)]
    elif tab in (7, 8):
        ctx['c'] = getattr(p, 'closeout', None)
        files = lambda kind: [x for d in Document.objects.filter(project=p, kind=kind).prefetch_related('versions__uploaded_by') for x in d.versions.all()]
        ctx['files_tech'] = files('CLOSEOUT')
        ctx['files_fin'] = files('CLOSEFIN') if money else []
        attach_open = p.stage == Stage.CLOSEOUT and p.status == Project.Status.ACTIVE
        ctx['attach_tech'] = attach_open and can['closeout_technical']
        ctx['attach_fin'] = attach_open and can['closeout_financial'] and money
        ctx['TECHNICAL'], ctx['FINANCIAL'] = TECHNICAL, FINANCIAL
        if money:
            ctx['costs'] = p.other_costs.all()
    return render(request, 'web/project.html', ctx)


def project(request, pk):
    return page(request, project_for(request, pk))


def intake_values(post):
    vals = {k: post.get(k, '') for k in FIELDS if k in post}
    if 'department' in post:
        vals['department'] = Department.objects.filter(pk=post.get('department') or 0).first()
    return vals


def rows_from(post):
    return [{'role': r, 'hours': h, 'amount': a} for r, h, a in zip(post.getlist('p_role'), post.getlist('p_hours'), post.getlist('p_amount'))]


@require_POST
def do(request, pk, action):
    p = project_for(request, pk)
    P, back = request.POST, f'/projects/{p.pk}/'
    here = lambda tab: f'{back}?tab={tab}'
    simple = {
        'intake_submit': (W.submit_intake, (), 'Submitted to Technical. They have been notified.', 1),
        'plan_submit': (W.submit_plan, (), 'Plan submitted to the Deputy GM for approval.', 1),
        'plan_approve': (W.decide_plan, (True,), 'Plan approved. The project moved to Proposal.', 3),
        'plan_return': (W.decide_plan, (False, P.get('note')), 'Plan returned to Technical.', 1),
        'proposal_ask': (W.ask_proposal_approval, (), 'Proposal sent to the BD Director for approval.', 3),
        'proposal_approve': (W.decide_proposal, (True, P.get('note')), 'Proposal approved.', 3),
        'proposal_return': (W.decide_proposal, (False, P.get('note')), 'Proposal returned to Business Development.', 3),
        'proposal_send': (W.send_proposal, (), 'Proposal submitted. The project moved to Award.', 4),
        'submission': (W.save_submission, ({k: P.get(k, '') for k in ('submitted', 'submitted_on', 'next_follow_up') if k in P},), 'Saved.', None),
        'decide': (W.decide, (P.get('decision'), P.get('date'), P.get('reference'), P.get('amount'), P.get('reason')), 'Client decision recorded.', None),
        'baseline_submit': (W.submit_baseline, (P.get('reason'),), 'Baseline submitted to the Technical Manager.', 5),
        'baseline_approve': (W.decide_baseline, (True, P.get('note')), 'Baseline approved. It is now the plan in force.', 5),
        'baseline_reject': (W.decide_baseline, (False, P.get('note')), 'Baseline rejected.', 5),
        'revision': (W.start_revision, (), 'A new baseline version was started. Change it and submit it for approval.', 5),
        'add_milestone': (W.start_addition, (), 'Add the new milestone below, then submit it to the Technical Manager.', 5),
        'ms_update': (W.update_milestone, (P.get('mid'), P.get('status'), P.get('progress'),
                                           P.getlist('delivered') if 'deliverables' in P else None), 'Milestone updated.', 6),
        'change_request': (W.save_change_request, (P.get('change_request'),), 'Change Request saved.', 6),
        'ms_finance': (W.report_to_finance, (P.get('mid'),), 'The completion e-mail was sent to Finance.', 6),
        'ms_reopen': (W.reopen_milestone, (P.get('mid'), P.get('reason')), 'Milestone reopened.', 6),
        'closeout_start': (W.start_closeout, (), 'Project moved to Closeout. Technical and Finance were notified.', 7),
        'close_tech': (W.close_technical, (set(P.getlist('tick')), P.get('note')), 'Technical closeout completed.', 7),
        'close_fin': (W.close_financial, (set(P.getlist('tick')), P.get('status')), 'Financial closeout completed.', 7),
        'close': (W.close_project, (), 'Project closed. Its records are now read-only.', 8),
        'status': (W.set_status, (P.get('status'), P.get('reason')), 'Project status changed.', None),
        'team': (W.assign_team, (P.get('manager'), P.getlist('members')), 'Team assigned.', 1),
    }
    if action in simple:
        fn, args, done, tab = simple[action]
        result = act(request, fn, p, *args, done=done)
        return redirect(here(tab) if tab is not None and result is not False else back)
    if action == 'intake_save':
        f = request.FILES.get('file')
        if act(request, W.save_intake, p, intake_values(P), done='' if f else 'First Interaction saved.') is not None and f:
            try:
                v = storage.store(request.user, p, 'INTAKE', f)
            except RuleError as exc:
                messages.warning(request, 'The details were saved, but the file was not attached.')
                report(request, exc)
            else:
                messages.success(request, f'First Interaction saved and {v.original_name} attached as version {v.number}.')
        return redirect(here(0))
    if action in ('plan_save', 'baseline_save', 'proposal_save'):
        try:
            if action == 'plan_save':
                W.save_plan(request.user, p, L.posted(P))
            elif action == 'baseline_save':
                W.save_baseline(request.user, p, L.posted(P))
            else:
                W.save_proposal(request.user, p, P, rows_from(P))
        except RuleError as exc:
            report(request, exc)
            if action == 'proposal_save':
                return redirect(here(3))
            return page(request, p, 1 if action == 'plan_save' else 5, override=L.posted(P))
        messages.success(request, 'Saved. When it is ready, press "Submit for approval" to send it to the Technical Manager.'
                         if action == 'baseline_save' else 'Saved.')
        return redirect(here({'plan_save': 1, 'baseline_save': 5, 'proposal_save': 3}[action]))
    raise Http404


def complete(request, pk, mid):
    """Shows the e-mail that will go out, then completes the milestone."""
    p = project_for(request, pk)
    m = p.milestones.filter(pk=mid, active=True).first()
    if not m:
        raise Http404
    if request.method == 'POST':
        ok = act(request, W.complete_milestone, p, m.pk, request.POST.get('date'), request.POST.get('note'),
                 done=f'"{m.name}" completed. The e-mail to the stakeholders is queued.')
        if ok is not None or m.pk and p.milestones.get(pk=m.pk).done:
            return redirect(f'/projects/{p.pk}/?tab=6')
    fig = for_project(p)
    left = [f for f in fig.milestones if not f.m.done and f.m.pk != m.pk]
    after = int(sum(f.planned * (100 if f.m.pk == m.pk else f.m.progress) for f in fig.milestones) / fig.planned) if fig.planned else 0
    return render(request, 'web/complete.html', {'p': p, 'm': m, 'after': after, 'left': len(left),
                                                 'has_hours': m.entries.filter(hours__gt=0).exists(),
                                                 'total': len(fig.milestones), 'today': timezone.localdate()})
