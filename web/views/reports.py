import datetime as dt
import io
from collections import OrderedDict
from decimal import Decimal

from django.db.models import Sum
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone

from accounts.models import Department
from core.audit import record
from core.models import Settings
from execution.metrics import ZERO, for_projects, missing_hours
from execution.models import Allocation, HourEntry, Milestone
from finance.costs import for_projects as costs_for
from projects.access import visible
from projects.models import Project, Stage

from .. import route
from .base import needs


# Job titles keep one colour across every department (categorical slots, in fixed order; a 9th title folds into "Other").
TITLE_SLOTS = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647']


def timing(ms, today):
    """Milestones by timing: completed before the due date, on it, or late (completed late or still open past it)."""
    out = {'early': 0, 'on_time': 0, 'late_done': 0, 'late_open': 0, 'running': 0}
    for _, f in ms:
        m = f.m
        if m.done and m.completed_on and m.due:
            out['early' if m.completed_on < m.due else 'on_time' if m.completed_on == m.due else 'late_done'] += 1
        elif not m.done and m.due and m.due < today:
            out['late_open'] += 1
        elif not m.done:
            out['running'] += 1
    out['overdue'] = out['late_done'] + out['late_open']
    out['judged'] = out['early'] + out['on_time'] + out['overdue']
    for k in ('early', 'on_time', 'overdue'):
        out[k + '_pct'] = round(out[k] * 100 / out['judged']) if out['judged'] else 0
    out['good_pct'] = out['early_pct'] + out['on_time_pct'] if out['judged'] else None
    return out


def departments(projects):
    """Per department: planned hours (approved baseline) and actual hours, with the actual hours split by job title."""
    ids = [p.pk for p in projects if p.stage >= Stage.EXECUTION]
    planned, actual, titles = {}, {}, {}
    for a in Allocation.objects.filter(milestone__project__in=ids, milestone__active=True).values(
            'milestone__project__department__name').annotate(s=Sum('hours')).order_by():
        planned[a['milestone__project__department__name'] or 'No department'] = a['s'] or ZERO
    for e in HourEntry.objects.filter(milestone__project__in=ids).values(
            'milestone__project__department__name', 'user__title').annotate(s=Sum('hours')).order_by():
        d, t = e['milestone__project__department__name'] or 'No department', (e['user__title'] or '').strip() or 'No title'
        actual.setdefault(d, {})
        actual[d][t] = actual[d].get(t, ZERO) + (e['s'] or ZERO)
        titles[t] = titles.get(t, ZERO) + (e['s'] or ZERO)
    order = [t for t, _ in sorted(titles.items(), key=lambda x: -x[1])]
    keep = order[:7] if len(order) > 8 else order
    colour = {t: TITLE_SLOTS[i] for i, t in enumerate(keep)}
    if len(order) > 8:
        colour['Other'] = '#8A94A6'
    rows = []
    for d in sorted(set(planned) | set(actual)):
        split = {}
        for t, h in actual.get(d, {}).items():
            split[t if t in colour else 'Other'] = split.get(t if t in colour else 'Other', ZERO) + h
        total = sum(split.values(), ZERO)
        plan = planned.get(d, ZERO)
        rows.append({'name': d, 'planned': plan, 'actual': total, 'used': round(total * 100 / plan) if plan else None,
                     'titles': [{'title': t, 'hours': h, 'colour': colour[t], 'pct': float(h * 100 / total) if total else 0}
                                for t, h in sorted(split.items(), key=lambda x: (x[0] == 'Other', -x[1]))]})
    scale = max([max(r['planned'], r['actual']) for r in rows] or [ZERO]) or 1
    for r in rows:
        r['planned_w'], r['actual_w'] = float(r['planned'] * 100 / scale), float(r['actual'] * 100 / scale)
    return rows, [{'title': t, 'colour': c} for t, c in colour.items()]


@needs('reports.view')
def dashboard(request):
    u = request.user
    projects = list(visible(u).select_related('closeout'))
    figs = for_projects(projects)
    ms = [(p, f) for p in projects for f in figs[p.pk].milestones]
    ex = [p for p in projects if p.stage >= Stage.EXECUTION]
    count = lambda s: sum(1 for _, f in ms if f.m.status == s)
    planned, actual = sum((figs[p.pk].planned for p in ex), ZERO), sum((figs[p.pk].actual for p in ex), ZERO)
    ctx = {
        'projects': [('Total', len(projects)), ('Active', sum(p.is_open for p in projects)),
                     ('Awarded', sum(1 for p in projects if p.stage >= Stage.BASELINE)),
                     ('Not awarded', sum(p.status == 'NOT_AWARDED' for p in projects)),
                     ('On hold', sum(p.status == 'ON_HOLD' for p in projects)),
                     ('In execution', sum(p.stage == Stage.EXECUTION for p in projects)),
                     ('In closeout', sum(p.stage == Stage.CLOSEOUT for p in projects)),
                     ('Closed', sum(p.stage == Stage.CLOSED for p in projects))],
        'milestones': [('Total', len(ms)), ('Completed', count('COMPLETED')), ('In progress', count('IN_PROGRESS')),
                       ('Pending', count('NOT_STARTED') + count('ON_HOLD')), ('Overdue', sum(f.late for _, f in ms)),
                       ('Completion', f'{round(count("COMPLETED") / len(ms) * 100)}%' if ms else '–')],
        'overdue': sum(f.late for _, f in ms),
        'hours': {'planned': planned, 'actual': actual, 'forecast': sum((figs[p.pk].forecast for p in ex), ZERO)},
        'by_project': [(p, figs[p.pk]) for p in ex],
        'scale': max([max(figs[p.pk].planned, figs[p.pk].actual) for p in ex] or [1]),
        'watch': [(p, f) for p, f in ms if f.late or f.at_risk or (f.over and not f.m.done)],
        'deviation': [(p, figs[p.pk]) for p in ex if figs[p.pk].deviation is not None and p.stage == Stage.EXECUTION],
        'missing': [{'p': a.milestone.project, 'who': a.user.label_for(u)} for a in missing_hours([p.pk for p in projects])]
                   if u.has('hours.view_all') else [],
        'today': timezone.localdate(),
        'timing': timing(ms, timezone.localdate()),
    }
    ctx['depts'], ctx['title_key'] = departments(projects)
    if u.has('finance.view'):
        won = [p for p in projects if p.approved_amount]
        costs = costs_for(won)
        ctx['money'] = {'proposed': sum((p.proposals.first().amount for p in projects if p.proposals.exists()), Decimal(0)),
                        'approved': sum((p.approved_amount for p in won), Decimal(0)),
                        'actual': sum((costs[p.pk].total for p in won), Decimal(0)),
                        'awaiting': sum(1 for p in projects if p.stage == Stage.CLOSEOUT and not p.closeout.financial_at)}
        ctx['money']['left'] = ctx['money']['approved'] - ctx['money']['actual']
    return render(request, 'web/dashboard.html', ctx)


FILTERS = ['project', 'client', 'department', 'member', 'role', 'status', 'stage', 'milestone']
GROUPS = [('project', 'Project'), ('client', 'Client'), ('department', 'Department'), ('milestone', 'Milestone'),
          ('role', 'Role'), ('member', 'Team member'), ('status', 'Milestone status'), ('stage', 'Project stage')]


def forecast(m, planned, spent):
    """Hours at completion, the same rule as the project figures: what was spent on a completed milestone; on one in
    progress, the hours so far scaled up by its progress; otherwise the plan (or what is spent already, if more)."""
    if m.done:
        return spent
    if m.progress:
        return max(spent, spent / m.progress * 100)
    return max(spent, planned)


def deviation_pct(planned, fc):
    return round((fc - planned) / planned * 100) if planned else None


def report_rows(request):
    """One row per person, role and milestone, with planned and actual hours within the filters."""
    u, g = request.user, request.GET
    projects = visible(u)
    names_ok = u.has('hours.view_all')
    allocs = Allocation.objects.filter(milestone__project__in=projects, milestone__active=True).select_related(
        'milestone__project__department', 'user')
    entries = HourEntry.objects.filter(milestone__project__in=projects)
    d1, d2 = g.get('from', ''), g.get('to', '')
    for name, val in (('date__gte', d1), ('date__lte', d2)):
        try:
            if val:
                entries = entries.filter(**{name: dt.date.fromisoformat(val)})
        except ValueError:
            pass
    actual = {(e['milestone'], e['role'], e['user']): e['s'] for e in entries.values('milestone', 'role', 'user').annotate(s=Sum('hours')).order_by()}
    # The forecast looks at the whole milestone, so it uses every hour recorded, whatever the date range.
    spent = {(e['milestone'], e['role'], e['user']): e['s'] for e in HourEntry.objects.filter(milestone__project__in=projects)
             .values('milestone', 'role', 'user').annotate(s=Sum('hours')).order_by()}
    rows, seen = [], set()

    def add(m, role, user, planned):
        p = m.project
        rows.append({'project': p.name, 'client': p.client or '–', 'department': str(p.department or '–'), 'milestone': m.name,
                     'status': m.get_status_display(), 'stage': p.stage_name, 'role': role,
                     'member': user.label_for(u) if names_ok or user.pk == u.pk else 'Team member',
                     'planned': planned, 'actual': actual.get((m.pk, role, user.pk), ZERO), 'pid': p.pk,
                     'forecast': forecast(m, planned, spent.get((m.pk, role, user.pk), ZERO))})
    for a in allocs:
        seen.add((a.milestone_id, a.role, a.user_id))
        add(a.milestone, a.role, a.user, a.hours)
    from accounts.models import User
    extra = [k for k in actual if k not in seen]
    if extra:
        ms = Milestone.objects.select_related('project__department').in_bulk({k[0] for k in extra})
        people = User.objects.in_bulk({k[2] for k in extra})
        for mid, role, uid in extra:
            add(ms[mid], role, people[uid], ZERO)
    options = {k: sorted({r[k] for r in rows}) for k in FILTERS}
    if not names_ok:
        options.pop('member')
    chosen = {k: g.get(k, '') for k in options}
    rows = [r for r in rows if all(not v or r[k] == v for k, v in chosen.items())]
    if d1 or d2:
        rows = [r for r in rows if r['actual'] or not d1 and not d2]
    by = g.get('by') if g.get('by') in dict(GROUPS) and (g.get('by') != 'member' or names_ok) else 'project'
    groups = OrderedDict()
    for r in sorted(rows, key=lambda r: str(r[by])):
        x = groups.setdefault(r[by], {'planned': ZERO, 'actual': ZERO, 'forecast': ZERO})
        x['planned'] += r['planned']
        x['actual'] += r['actual']
        x['forecast'] += r['forecast']
    return rows, groups, options, chosen, by


@needs('reports.view')
def reports(request):
    rows, groups, options, chosen, by = report_rows(request)
    if request.GET.get('export') == 'xlsx':
        return export(request, rows, by)
    tp, ta = sum((x['planned'] for x in groups.values()), ZERO), sum((x['actual'] for x in groups.values()), ZERO)
    tf = sum((x['forecast'] for x in groups.values()), ZERO)
    return render(request, 'web/reports.html', {
        'groups': groups.items(), 'by': by, 'by_label': dict(GROUPS)[by], 'group_choices': [g for g in GROUPS if g[0] in options or g[0] == 'project'],
        'filters': [(k, k.title() if k != 'member' else 'Team member', options[k], chosen[k]) for k in options],
        'total': {'planned': tp, 'actual': ta, 'forecast': tf}, 'threshold': Settings.get().deviation_pct, 'scale': max([max(x['planned'], x['actual']) for x in groups.values()] or [1]),
        'd_from': request.GET.get('from', ''), 'd_to': request.GET.get('to', ''), 'count': len(rows)})


def xlsx(title, header, rows):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = title[:30]
    ws.append(header)
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color='1B365D'), PatternFill('solid', fgColor='EEF2F8')
    for r in rows:
        ws.append([float(v) if isinstance(v, Decimal) else ('\'' + v if isinstance(v, str) and v[:1] in '=+-@' else v) for v in r])
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = min(48, max(10, *(len(str(c.value or '')) + 2 for c in col)))
    ws.freeze_panes = 'A2'
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def send_xlsx(name, data):
    r = HttpResponse(data, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    r['Content-Disposition'] = f'attachment; filename="{name}-{timezone.localdate():%Y%m%d}.xlsx"'
    return r


def export(request, rows, by):
    header = ['Project', 'Client', 'Department', 'Stage', 'Milestone', 'Milestone status', 'Role', 'Team member',
              'Planned hours', 'Actual hours', 'Remaining hours', 'Variance hours', 'Variance %',
              'Forecast at completion', 'Deviation hours', 'Deviation %']
    data = [[r['project'], r['client'], r['department'], r['stage'], r['milestone'], r['status'], r['role'], r['member'],
             r['planned'], r['actual'], r['planned'] - r['actual'], r['actual'] - r['planned'],
             round((r['actual'] - r['planned']) / r['planned'] * 100) if r['planned'] else 'n/a',
             round(r['forecast'], 2), round(r['forecast'] - r['planned'], 2),
             deviation_pct(r['planned'], r['forecast']) if r['planned'] else 'n/a'] for r in rows]
    record(request.user, 'report_exported', f'Exported the hours report ({len(rows)} rows)', new=dict(request.GET.items()))
    return send_xlsx('pmo-hours', xlsx('Hours', header, data))
