import datetime as dt
import secrets
import string

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from accounts.models import Department, Role, User
from accounts.permissions import CATALOGUE, FULL_ACCESS
from core.audit import changes, record
from core.errors import RuleError
from core.models import AuditEvent, Notification, NotificationRule, Settings
from core.notify import account_email, requeue, send_due
from finance.models import Rate
from projects import workflow as W
from projects.access import visible

from .base import act, needs, report
from .reports import send_xlsx, xlsx


def temp_password():
    alphabet = string.ascii_letters + string.digits
    while True:
        pw = ''.join(secrets.choice(alphabet) for _ in range(12))
        if any(c.isdigit() for c in pw) and any(c.isalpha() for c in pw):
            return pw


@needs('admin.users')
def users(request):
    return render(request, 'web/admin/users.html', {
        'users': User.objects.prefetch_related('roles').select_related('department'), 'roles': Role.objects.all(),
        'catalogue': CATALOGUE, 'departments': Department.objects.all(), 'full_access': FULL_ACCESS})


@needs('admin.users')
def user_edit(request, pk=None):
    u = User.objects.filter(pk=pk).first() if pk else None
    if pk and not u:
        raise Http404
    errors, shown_pw = [], ''
    if request.method == 'POST':
        P = request.POST
        before = {'username': u.username, 'full_name': u.full_name, 'email': u.email, 'title': u.title,
                  'department': str(u.department or ''), 'roles': sorted(r.code for r in u.roles.all()), 'active': u.is_active} if u else {}
        username = P.get('username', '').strip()
        if not username or not username.replace('.', '').replace('_', '').replace('-', '').isalnum():
            errors.append('Username: use letters, digits, dots, dashes or underscores.')
        elif User.objects.filter(username__iexact=username).exclude(pk=u.pk if u else None).exists():
            errors.append('This username is already used.')
        if not P.get('full_name', '').strip():
            errors.append('Write the full name.')
        email = P.get('email', '').strip()
        if email and ('@' not in email or ' ' in email or '.' not in email.split('@')[-1]):
            errors.append('E-mail: write a valid address.')
        elif not email and u is None:
            errors.append('E-mail: needed, so the temporary password can be sent to the new user.')
        roles = Role.objects.filter(pk__in=P.getlist('roles'))
        if not roles:
            errors.append('Choose at least one role.')
        if u and u.pk == request.user.pk and (P.get('active') != 'on' or not roles.filter(code='admin').exists()):
            errors.append('You cannot remove your own Admin role or deactivate yourself.')
        if not errors:
            with transaction.atomic():
                new = u is None
                if new:
                    u = User(must_change=True)
                    shown_pw = temp_password()
                    u.set_password(shown_pw)
                u.username, u.full_name, u.email, u.title = username, P.get('full_name').strip()[:150], P.get('email', '').strip()[:254], P.get('title', '').strip()[:80]
                u.department = Department.objects.filter(pk=P.get('department') or 0).first()
                u.is_active = P.get('active') == 'on' or new
                u.save()
                u.roles.set(roles)
                after = {'username': u.username, 'full_name': u.full_name, 'email': u.email, 'title': u.title,
                         'department': str(u.department or ''), 'roles': sorted(r.code for r in roles), 'active': u.is_active}
                old, newv = changes(before, after)
                record(request.user, 'user_created' if new else 'user_changed', f'{"Created" if new else "Changed"} user {u.username}', old=old or None, new=newv)
            if shown_pw:
                n = account_email(u, shown_pw, by=request.user)
                return render(request, 'web/admin/password_shown.html', {'u': u, 'pw': shown_pw, 'n': n})
            messages.success(request, 'User saved.')
            return redirect('/admin/users/')
    return render(request, 'web/admin/user_edit.html', {'u': u, 'errors': errors, 'roles': Role.objects.all(),
                                                        'departments': Department.objects.all(), 'post': request.POST})


@needs('admin.users')
@require_POST
def user_reset(request, pk):
    u = User.objects.filter(pk=pk).first()
    if not u:
        raise Http404
    pw = temp_password()
    u.set_password(pw)
    u.must_change, u.failed_logins, u.locked_until = True, 0, None
    u.save()
    record(request.user, 'password_reset', f'Reset the password of {u.username}')
    n = account_email(u, pw, reset=True, by=request.user)
    return render(request, 'web/admin/password_shown.html', {'u': u, 'pw': pw, 'n': n, 'reset': True})


@needs('admin.users')
@require_POST
def roles_save(request):
    with transaction.atomic():
        for role in Role.objects.select_for_update():
            if role.code in FULL_ACCESS:
                continue
            new = sorted(request.POST.getlist(f'perm_{role.pk}'))
            old = sorted(role.permissions)
            if new != old:
                role.permissions = new
                role.save()
                record(request.user, 'role_changed', f'Changed the permissions of {role.name}', old={'permissions': old}, new={'permissions': role.permissions})
    messages.success(request, 'Role permissions saved.')
    return redirect('/admin/users/#roles')


@needs('admin.settings')
def settings_view(request):
    s = Settings.get()
    fields = [('at_risk_pct', 1, 100), ('progress_gap', 1, 100), ('deviation_pct', 1, 100), ('max_daily_hours', 1, 24)]
    if request.method == 'POST':
        P, errors, before = request.POST, [], {f: getattr(s, f) for f, *_ in fields}
        for f, lo, hi in fields:
            try:
                v = float(P.get(f, ''))
                if not lo <= v <= hi:
                    raise ValueError
                setattr(s, f, v if f == 'max_daily_hours' else int(v))
            except ValueError:
                errors.append(f'{s._meta.get_field(f).verbose_name}: use a number from {lo} to {hi}.')
        if errors:
            messages.error(request, 'Please correct these points:||' + '||'.join(errors), extra_tags='list')
        else:
            s.save()
            old, new = changes(before, {f: getattr(s, f) for f, *_ in fields})
            if new:
                record(request.user, 'settings_changed', 'Changed the warning thresholds', old=old, new=new)
            for rule in NotificationRule.objects.all():
                old_r = (rule.enabled, sorted(rule.roles.values_list('code', flat=True)), rule.extra_emails)
                rule.enabled = rule.mandatory or P.get(f'en_{rule.pk}') == 'on'
                rule.extra_emails = ', '.join(e.strip() for e in P.get(f'ex_{rule.pk}', '').split(',') if '@' in e)[:1000]
                rule.save()
                rule.roles.set(Role.objects.filter(pk__in=P.getlist(f'ro_{rule.pk}')))
                new_r = (rule.enabled, sorted(rule.roles.values_list('code', flat=True)), rule.extra_emails)
                if old_r != new_r:
                    record(request.user, 'notification_rule_changed', f'Changed who is told: {rule.label}',
                           old={'enabled': old_r[0], 'roles': old_r[1], 'extra': old_r[2]}, new={'enabled': new_r[0], 'roles': new_r[1], 'extra': new_r[2]})
            messages.success(request, 'Settings saved.')
            return redirect('/admin/settings/')
    from core.notify import EVENTS
    order = list(EVENTS)
    rules = sorted(NotificationRule.objects.prefetch_related('roles'), key=lambda r: order.index(r.event) if r.event in order else len(order))
    return render(request, 'web/admin/settings.html', {'s': s, 'rules': rules,
                                                       'roles': Role.objects.all(),
                                                       'departments': Department.objects.all()})


@needs('admin.settings')
@require_POST
def department_add(request):
    code, name = request.POST.get('code', '').strip().upper()[:10], request.POST.get('name', '').strip()[:100]
    if code.isalnum() and name and not Department.objects.filter(code=code).exists():
        Department.objects.create(code=code, name=name)
        record(request.user, 'department_added', f'Added department {name} ({code})')
        messages.success(request, 'Department added.')
    else:
        messages.error(request, 'Write a new short code (letters and digits) and a name.')
    return redirect('/admin/settings/#departments')


@needs('admin.settings')
def notifications(request):
    if request.method == 'POST':
        n = Notification.objects.filter(pk=request.POST.get('id') or 0).first()
        if n and n.resendable:
            requeue(n, request.user)
            sent, failed = send_due()
            messages.success(request, f'Queued again. Sent now: {sent}.' if sent else 'Queued again.')
        return redirect('/notifications/')
    q = Notification.objects.select_related('project', 'milestone')
    st = request.GET.get('status', '')
    if st:
        q = q.filter(status=st)
    page = Paginator(q, 50).get_page(request.GET.get('page'))
    from django.conf import settings
    return render(request, 'web/notifications.html', {'page': page, 'status': st, 'statuses': Notification.Status.choices,
                                                      'configured': settings.EMAIL_CONFIGURED})


@needs('audit.view')
def audit(request):
    u, g = request.user, request.GET
    q = AuditEvent.objects.select_related('user', 'project')
    if not u.has('finance.view'):
        q = q.filter(has_money=False)
    if not u.has('projects.view_all'):
        q = q.filter(project__in=visible(u)) | q.filter(project__isnull=True, user=u)
    if g.get('project'):
        q = q.filter(project_id=g.get('project') if g.get('project').isdigit() else 0)
    if g.get('user'):
        q = q.filter(username=g.get('user'))
    if g.get('action'):
        q = q.filter(action=g.get('action'))
    for name, val in (('at__date__gte', g.get('from')), ('at__date__lte', g.get('to'))):
        try:
            if val:
                q = q.filter(**{name: dt.date.fromisoformat(val)})
        except ValueError:
            pass
    if g.get('export') == 'xlsx':
        rows = [[e.at.strftime('%Y-%m-%d %H:%M'), e.user.label_for(u) if e.user else 'System', e.action, e.summary,
                 e.project.name if e.project else '', str(e.old or ''), str(e.new or ''), e.reason, e.ip or ''] for e in q[:20000]]
        record(u, 'audit_exported', f'Exported the audit trail ({len(rows)} rows)')
        return send_xlsx('pmo-audit', xlsx('Audit', ['When', 'User', 'Action', 'Summary', 'Project', 'Previous value', 'New value', 'Reason', 'IP'], rows))
    page = Paginator(q, 100).get_page(g.get('page'))
    return render(request, 'web/audit.html', {
        'page': page, 'events': [{'e': e, 'who': e.user.label_for(u) if e.user else 'System'} for e in page],
        'projects': visible(u).order_by('name'), 'actions': AuditEvent.objects.values_list('action', flat=True).distinct().order_by('action'),
        'users': User.objects.order_by('username').values_list('username', flat=True) if u.has('names.view') else [],
        'g': g})


@needs('finance.edit')
def rates(request):
    if request.method == 'POST':
        act(request, W.set_rate, request.POST.get('role'), request.POST.get('amount'), request.POST.get('valid_from'), done='Rate saved.')
        return redirect('/rates/')
    from execution.models import Allocation
    roles = sorted(set(Allocation.objects.values_list('role', flat=True)) | set(Rate.objects.values_list('role', flat=True)))
    have = {r.casefold() for r in Rate.objects.values_list('role', flat=True)}
    return render(request, 'web/rates.html', {'rates': Rate.objects.all(), 'missing': [r for r in roles if r.casefold() not in have], 'roles': roles})
