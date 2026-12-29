from pathlib import Path

from projects.access import visible

NAV = [('home', 'Route', 'route', None), ('dashboard', 'Dashboard', 'dash', 'reports.view'),
       ('hours', 'My Hours', 'hrs', 'hours.log'), ('reports', 'Reports', 'rep', 'reports.view'),
       ('notifications', 'Notifications', 'mail', 'admin.settings'), ('audit', 'Audit Trail', 'aud', 'audit.view'),
       ('rates', 'Rates', 'rep', 'finance.edit'), ('admin_users', 'Users & Roles', 'user', 'admin.users')]


def navigation(request):
    u = request.user
    if not getattr(u, 'is_authenticated', False) or u.must_change:
        return {}
    name = getattr(request.resolver_match, 'url_name', '') or ''
    section = {'project': 'home', 'complete': 'home', 'search': 'home'}.get(name, name)
    if name.startswith('admin_'):
        section = 'admin_users'
    tree = {}
    for p in visible(u).only('id', 'name', 'client').order_by('client', 'name'):
        tree.setdefault(p.client or 'No client yet', []).append(p)
    return {'nav': [(k, label, icon, k == section) for k, label, icon, perm in NAV if not perm or u.has(perm)],
            'tree': sorted(tree.items()), 'can_money': u.has('finance.view'), 'can_intake': u.has('intake.edit'), 'can_settings': u.has('admin.settings'), 'can_reports': u.has('reports.view'), 'me_role': ', '.join(r.name for r in u.roles.all())}


ASSETS = [Path(__file__).parent / 'static' / 'web' / n for n in ('pmo.js', 'pmo.css')]


def assets(request):
    """A version number on the script and style links, so a browser loads them again after every change."""
    return {'asset_v': int(max(f.stat().st_mtime for f in ASSETS))}
