import contextvars
import datetime as dt
from decimal import Decimal

from .models import AuditEvent

# Set per request by AccessMiddleware so services do not need the request object.
current_ip = contextvars.ContextVar('current_ip', default=None)


def plain(v):
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, dict):
        return {str(k): plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [plain(x) for x in v]
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return str(v)


def record(user, action, summary='', *, old=None, new=None, reason='', project=None, milestone=None, document=None,
           has_money=False):
    if user is not None and not getattr(user, 'pk', None):
        user = None
    return AuditEvent.objects.create(
        user=user, username=user.username if user else 'system', action=action, summary=str(summary)[:500],
        old=plain(old), new=plain(new), reason=reason or '', project=project, milestone=milestone, document=document,
        has_money=has_money, ip=current_ip.get())


def changes(before, after):
    """Keep only the keys whose value changed."""
    before, after = plain(before), plain(after)
    keys = [k for k in after if before.get(k) != after.get(k)]
    return {k: before.get(k) for k in keys}, {k: after[k] for k in keys}
