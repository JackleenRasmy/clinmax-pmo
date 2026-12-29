"""Planned, actual, remaining, variance and forecast at person, milestone and project level."""
import datetime as dt
from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from core.models import Settings

from .models import Allocation, HourEntry, Milestone

ZERO = Decimal(0)


def pct(part, whole):
    return round(part / whole * 100) if whole else None


class Figures:
    """Shared arithmetic: variance is actual minus planned; the percentage has no meaning without a plan."""
    planned = actual = ZERO

    @property
    def remaining(self):
        return self.planned - self.actual

    @property
    def variance(self):
        return self.actual - self.planned

    @property
    def variance_pct(self):
        return pct(self.variance, self.planned)

    @property
    def over(self):
        return self.actual > self.planned


class PersonLine(Figures):
    def __init__(self, role, user, planned=ZERO, actual=ZERO):
        self.role, self.user, self.planned, self.actual = role, user, planned, actual


class MilestoneFigures(Figures):
    def __init__(self, m, lines, cfg, today):
        self.m, self.lines = m, lines
        self.planned = sum((x.planned for x in lines), ZERO)
        self.actual = sum((x.actual for x in lines), ZERO)
        self.late = not m.done and m.due < today
        self.days_late = (today - m.due).days if self.late else 0
        self.used = pct(self.actual, self.planned)
        if m.done:
            self.forecast = self.actual
        elif m.progress:
            self.forecast = max(self.actual, self.actual / m.progress * 100)
        else:
            self.forecast = max(self.actual, self.planned)
        used = self.used or 0
        self.at_risk = not m.done and self.actual > 0 and (
            used >= cfg.at_risk_pct or used - m.progress >= cfg.progress_gap)


class ProjectFigures(Figures):
    def __init__(self, milestones, cfg):
        self.milestones = milestones
        self.planned = sum((x.planned for x in milestones), ZERO)
        self.actual = sum((x.actual for x in milestones), ZERO)
        self.forecast = sum((x.forecast for x in milestones), ZERO)
        weight = sum((x.planned * x.m.progress for x in milestones), ZERO)
        self.progress = int(weight / self.planned) if self.planned else 0
        self.late = any(x.late for x in milestones)
        self.at_risk = any(x.at_risk for x in milestones)
        self.done = bool(milestones) and all(x.m.done for x in milestones)
        gap = pct(self.forecast - self.planned, self.planned)
        self.deviation = gap if gap is not None and abs(gap) >= cfg.deviation_pct else None

    @property
    def alert(self):
        return self.late or self.at_risk or any(x.over and not x.m.done for x in self.milestones)


def for_projects(projects):
    """{project id: ProjectFigures}, with the same few queries for one project or a hundred."""
    ids = [p.pk for p in projects]
    cfg, today = Settings.get(), timezone.localdate()
    lines = defaultdict(dict)
    for a in Allocation.objects.filter(milestone__project__in=ids).select_related('user'):
        lines[a.milestone_id][(a.role, a.user_id)] = PersonLine(a.role, a.user, planned=a.hours)
    spent = (HourEntry.objects.filter(milestone__project__in=ids).values('milestone', 'role', 'user')
             .annotate(h=Sum('hours')).order_by())
    from accounts.models import User
    people = User.objects.in_bulk({s['user'] for s in spent})
    for s in spent:
        line = lines[s['milestone']].setdefault((s['role'], s['user']), PersonLine(s['role'], people[s['user']]))
        line.actual = s['h']
    by_project = defaultdict(list)
    for m in Milestone.objects.filter(project__in=ids, active=True):
        by_project[m.project_id].append(MilestoneFigures(m, list(lines[m.pk].values()), cfg, today))
    return {pk: ProjectFigures(by_project[pk], cfg) for pk in ids}


def for_project(project):
    return for_projects([project])[project.pk]


def week_start(day):
    """The working week starts on Sunday."""
    return day - dt.timedelta(days=(day.weekday() + 1) % 7)


def missing_hours(projects):
    """People on a running milestone who recorded nothing in the last complete working week."""
    start = week_start(timezone.localdate()) - dt.timedelta(days=7)
    end = start + dt.timedelta(days=4)
    running = (Allocation.objects.filter(milestone__project__in=projects, milestone__active=True,
                                         milestone__status=Milestone.Status.IN_PROGRESS, milestone__start__lte=start)
               .select_related('user', 'milestone__project'))
    logged = set(HourEntry.objects.filter(date__range=(start, end), hours__gt=0).values_list('user', flat=True))
    out = {}
    for a in running:
        if a.user_id not in logged:
            out.setdefault((a.milestone.project_id, a.user_id), a)
    return list(out.values())
