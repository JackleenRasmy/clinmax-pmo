import datetime as dt
from collections import defaultdict
from decimal import Decimal

from django.contrib import messages
from django.db.models import Sum
from django.shortcuts import redirect, render
from django.utils import timezone

from baseline.models import BaselineLine
from core.errors import RuleError
from execution.metrics import week_start
from execution.models import Allocation, HourEntry
from projects import workflow as W
from projects.models import Project, Stage

from .base import needs, report



def parse_week(text):
    try:
        return week_start(dt.date.fromisoformat(text))
    except (TypeError, ValueError):
        return week_start(timezone.localdate())


@needs('hours.log')
def hours(request):
    u, today = request.user, timezone.localdate()
    start = parse_week(request.GET.get('week') or request.POST.get('week'))
    days = [start + dt.timedelta(days=i) for i in range(5)]
    allocs = (Allocation.objects.filter(user=u, milestone__active=True, milestone__project__stage__in=(Stage.EXECUTION, Stage.CLOSEOUT, Stage.CLOSED))
              .select_related('milestone__project').order_by('milestone__project__name', 'milestone__order'))
    entries = {(e.milestone_id, e.deliverable_id, e.role, e.date): e
               for e in HourEntry.objects.filter(user=u, date__range=(days[0], days[-1]))}
    # Each milestone line is split into the deliverables this person works on in the approved baseline.
    mine = defaultdict(list)
    for r in BaselineLine.objects.select_related('baseline').filter(user=u, baseline__status='APPROVED', baseline__project__stage__in=(Stage.EXECUTION, Stage.CLOSEOUT, Stage.CLOSED)):
        mine[(r.baseline.project_id, r.milestone_name, r.role)].append(r)
    rows = []
    for a in allocs:
        m, p = a.milestone, a.milestone.project
        by_name = {d.name: d for d in m.deliverables.all()}
        parts = []  # (deliverable or None, planned hours)
        for r in mine.get((p.pk, m.name, a.role), []):
            d = by_name.get(r.deliverable)
            if d and d not in [x for x, _ in parts]:
                parts.append((d, sum((x.hours or 0 for x in mine[(p.pk, m.name, a.role)] if x.deliverable == r.deliverable), Decimal(0))))
        if not parts or any((m.pk, None, a.role, d) in entries for d in days):
            parts.append((None, a.hours if not parts else None))  # no deliverables, or hours saved before them
        waiting = None if m.done or p.stage != Stage.EXECUTION else W.waiting_for(m)  # milestones run in order
        locked = p.stage != Stage.EXECUTION or p.status != Project.Status.ACTIVE or m.done or m.status == 'ON_HOLD' or bool(waiting)
        for d, planned in parts:
            did = d.pk if d else None
            had = any((m.pk, did, a.role, day) in entries for day in days)
            if (m.done and not had) or (p.stage != Stage.EXECUTION and not had):
                continue
            spent = HourEntry.objects.filter(milestone=m, deliverable=did, user=u, role=a.role).aggregate(s=Sum('hours'))['s'] or 0
            cells = []
            for day in days:
                e = entries.get((m.pk, did, a.role, day))
                name = f'h|{m.pk}|{did or ""}|{day.isoformat()}|{a.role}'
                cells.append({'name': name, 'value': e.hours if e else '', 'locked': locked or day > today,
                              'posted': request.POST.get(name) if request.method == 'POST' else None})
            rows.append({'a': a, 'm': m, 'p': p, 'd': d, 'cells': cells, 'total': sum((c['value'] or 0 for c in cells), Decimal(0)),
                         'left': planned - spent if planned is not None else None, 'locked': locked, 'waiting': waiting})
    if request.method == 'POST':
        cells = {}
        for k, v in request.POST.items():
            if k.startswith('h|'):
                try:
                    _, mid, did, day, role = k.split('|', 4)
                    cells[(int(mid), int(did) if did else None, role, dt.date.fromisoformat(day))] = v
                except ValueError:
                    continue
        try:
            n = W.save_hours(u, cells, request.POST.get('description', ''), request.POST.get('reason', ''),
                             request.POST.get('change_request') == 'yes')
        except RuleError as exc:
            report(request, exc)
        else:
            messages.success(request, f'Saved. {n} change{"s" if n != 1 else ""} recorded.' if n else 'Nothing changed.')
            return redirect(f'/hours/?week={start.isoformat()}')
    totals = [sum((r['cells'][i]['value'] or 0 for r in rows), Decimal(0)) for i in range(5)]
    all_day = {d: HourEntry.objects.filter(user=u, date=d).aggregate(s=Sum('hours'))['s'] or 0 for d in days}
    empty = [d for d in days if d < today and not all_day[d]] if rows else []
    return render(request, 'web/hours.html', {
        'rows': rows, 'days': days, 'totals': totals, 'week_total': sum(totals), 'today': today, 'empty': empty,
        'prev': (start - dt.timedelta(days=7)).isoformat(), 'next': (start + dt.timedelta(days=7)).isoformat(),
        'is_current': start == week_start(today), 'week': start.isoformat(), 'post': request.POST})
