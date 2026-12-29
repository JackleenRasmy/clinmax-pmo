import functools

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect

from core.errors import AccessDenied, RuleError
from projects.access import visible


def needs(perm):
    def wrap(view):
        @functools.wraps(view)
        def inner(request, *a, **kw):
            if not request.user.has(perm):
                raise PermissionDenied
            return view(request, *a, **kw)
        return inner
    return wrap


def project_for(request, pk):
    p = visible(request.user).filter(pk=pk).first()
    if not p:
        raise Http404('Project not found')
    return p


def report(request, exc):
    if isinstance(exc, AccessDenied):
        messages.error(request, exc.problems[0] if exc.problems else 'Not allowed.')
    elif len(exc.problems) == 1:
        messages.error(request, exc.problems[0])
    else:
        messages.error(request, 'Please correct these points:||' + '||'.join(exc.problems), extra_tags='list')


def act(request, fn, *args, done='', to=None, **kw):
    """Run a workflow action; show its result or every reason it was refused."""
    try:
        result = fn(request.user, *args, **kw)
    except RuleError as exc:
        report(request, exc)
        return None if to is None else redirect(to)
    if done:
        messages.success(request, done)
    return result if to is None else redirect(to)
