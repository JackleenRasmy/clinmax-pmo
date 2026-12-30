from django.db.models import Q
from django.shortcuts import render
from django.utils import timezone

from execution.metrics import for_projects
from projects.access import visible
from projects.models import Project, Stage

from .. import route
from ..tasks import tasks


def rows_for(projects, user):
    figs = for_projects(projects)
    return [{'p': p, 'cells': route.cells(p, figs[p.pk]), 'waiting': route.waiting(p, figs[p.pk]),
             'hot': route.state(p, figs[p.pk]) == 'bad', 'fig': figs[p.pk]} for p in projects], figs


def home(request):
    u = request.user
    projects = list(visible(u).select_related('closeout').order_by('stage', 'name'))
    rows, figs = rows_for(projects, u)
    counts = {}
    for p in projects:
        counts[p.stage] = counts.get(p.stage, 0) + 1
    clients = sorted({p.client for p in projects if p.client})
    return render(request, 'web/home.html', {
        'rows': rows, 'head': route.header(counts), 'clients': clients, 'stages': [(i, route.NAMES[i]) for i in route.SHOWN],
        'tasks': tasks(u, projects, figs), 'today': timezone.localdate()})


def search(request):
    q = request.GET.get('q', '').strip()[:80]
    found = []
    if q:
        found = list(visible(request.user).filter(Q(name__icontains=q) | Q(code__icontains=q) | Q(client__icontains=q)
                                                   | Q(milestones__name__icontains=q)).distinct().order_by('name')[:50])
    rows, _ = rows_for(found, request.user)
    return render(request, 'web/search.html', {'q': q, 'rows': rows})
