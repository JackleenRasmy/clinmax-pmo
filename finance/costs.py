"""Actual cost = hours x role rate on the day of the work + other costs entered by Finance."""
from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum

from execution.models import HourEntry

from .models import OtherCost, Rate


class Cost:
    def __init__(self):
        self.by_role = defaultdict(lambda: [Decimal(0), Decimal(0)])  # role -> hours, cost
        self.other = Decimal(0)
        self.no_rate = set()

    @property
    def total(self):
        return sum((c for _, c in self.by_role.values()), Decimal(0)) + self.other


def for_projects(projects):
    ids = [p.pk for p in projects]
    rates = defaultdict(list)
    for r in Rate.objects.order_by('-valid_from'):
        rates[r.role.casefold()].append((r.valid_from, r.amount))
    out = {pk: Cost() for pk in ids}
    rows = (HourEntry.objects.filter(milestone__project__in=ids).values('milestone__project', 'role', 'date')
            .annotate(h=Sum('hours')).order_by())
    for e in rows:
        cost = out[e['milestone__project']]
        rate = next((a for d, a in rates[e['role'].casefold()] if d <= e['date']), None)
        if rate is None and e['h']:
            cost.no_rate.add(e['role'])
        cell = cost.by_role[e['role']]
        cell[0] += e['h']
        cell[1] += e['h'] * (rate or 0)
    for o in OtherCost.objects.filter(project__in=ids).values('project').annotate(s=Sum('amount')).order_by():
        out[o['project']].other = o['s']
    return out
