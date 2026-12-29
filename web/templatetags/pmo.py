from decimal import Decimal

from django import template
from django.utils.html import format_html
from django.utils.safestring import mark_safe

register = template.Library()
ICONS = {'route': 'M4 6h5M15 6h5M9 6a3 3 0 1 0 6 0 3 3 0 1 0-6 0M4 18h5M15 18h5M9 18a3 3 0 1 0 6 0 3 3 0 1 0-6 0',
         'dash': 'M4 4h7v7H4zM13 4h7v4h-7zM13 11h7v9h-7zM4 14h7v6H4z', 'hrs': 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M12 7v5l3 2',
         'rep': 'M4 20V4M4 20h16M8 16v-4M12 16V8M16 16v-6', 'mail': 'M3 6h18v12H3zM3 7l9 6 9-6', 'aud': 'M6 3h12v18H6zM9 8h6M9 12h6M9 16h3',
         'user': 'M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7M3 20c0-4 2.5-6 6-6s6 2 6 6M16 5a3 3 0 0 1 0 6M18 14c2 1 3 3 3 6',
         'out': 'M10 4H4v16h6M9 12h11M16 8l4 4-4 4', 'proj': 'M4 6h6l2 2h8v11H4z', 'ch': 'M8 4l8 8-8 8', 'plus': 'M12 5v14M5 12h14',
         'ok': 'M5 13l4 4L19 7', 'go': 'M12 3v4M12 17v4M3 12h4M17 12h4M5.6 5.6l2.9 2.9M15.5 15.5l2.9 2.9M5.6 18.4l2.9-2.9M15.5 8.5l2.9-2.9',
         'bad': 'M12 5v9M12 18.5v.5', 'na': 'M7 7l10 10M17 7L7 17', 'dl': 'M12 4v11M8 11l4 4 4-4M5 20h14',
         'find': 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14M16 16l4 4', 'file': 'M7 3h7l4 4v14H7zM14 3v4h4', 'up': 'M12 20V9M8 13l4-4 4 4M5 4h14'}


@register.simple_tag
def icon(name, cls=''):
    return format_html('<svg class="i {}" viewBox="0 0 24 24" aria-hidden="true"><path d="{}"/></svg>', cls, ICONS.get(name, ''))


@register.filter
def h(value):
    """Hours: 12, 12.5; dash for nothing."""
    if value is None or value == '':
        return '–'
    v = Decimal(value).quantize(Decimal('0.1'))
    return f'{v:,.1f}'.rstrip('0').rstrip('.') if v % 1 else f'{v:,.0f}'


@register.filter
def money(value, currency='USD'):
    if value is None or value == '':
        return '–'
    sym = {'USD': '$', 'EUR': '€', 'GBP': '£'}.get(currency or 'USD')
    v = f'{Decimal(value):,.0f}'
    return f'{sym}{v}' if sym else f'{v} {currency}'


@register.simple_tag
def variance(planned, actual):
    planned, actual = Decimal(planned or 0), Decimal(actual or 0)
    d = actual - planned
    sign = '+' if d > 0 else ''
    # The percentage only means something once hours are recorded; before that it would always read -100%.
    pct = f' ({sign}{round(d / planned * 100)}%)' if planned and actual else ''
    return format_html('<span class="{}">{}{} h{}</span>', 'red' if d > 0 else '', sign, h(d), pct)


@register.simple_tag
def deviation(planned, fc, threshold=None):
    """Forecast at completion against the plan: +12 h (+20%). Red when heading over the plan; bold past the alert level."""
    planned, fc = Decimal(planned or 0), Decimal(fc or 0)
    d = (fc - planned).quantize(Decimal('0.01'))
    if not planned:
        return format_html('<span class="mu">{}</span>', '–' if not fc else f'+{h(d)} h')
    p = round(d / planned * 100)
    sign = '+' if d > 0 else ''
    cls = ('red' if d > 0 else 'okt' if d < 0 else 'mu') + (' b' if threshold is not None and abs(p) >= threshold else '')
    return format_html('<span class="{}">{}{} h ({}{}%)</span>', cls, sign, h(d), sign, p)


@register.simple_tag
def hbar(planned, actual, forecast=None, scale=None):
    p, a = float(planned or 0), float(actual or 0)
    fo = float(forecast or 0)
    m = float(scale or 0) or max(p, a, fo) * 1.02 or 1
    w = max(p, a) / m * 100
    fill = min(a, p) / max(p, a) * 100 if max(p, a) else 0
    over = f'<u style="left:{p / a * 100:.1f}%;width:{(a - p) / a * 100:.1f}%"></u>' if a > p else ''
    fmark = f'<s style="left:{fo / max(p, a) * 100:.1f}%"></s>' if fo and abs(fo - a) > 1 and max(p, a) else ''
    return mark_safe(f'<div class="hb" style="width:{min(w, 100):.1f}%" title="Planned {h(p)} h, actual {h(a)} h">'
                     f'<i style="width:{fill:.1f}%"></i>{over}{fmark}</div>')


@register.simple_tag
def who(user, viewer):
    return user.label_for(viewer) if user else '–'


@register.filter
def get(d, key):
    try:
        return d.get(key) if hasattr(d, 'get') else d[key]
    except (KeyError, IndexError, TypeError):
        return None


@register.simple_tag(takes_context=True)
def qs(context, **kw):
    """The current query string with some values replaced."""
    q = context['request'].GET.copy()
    for k, v in kw.items():
        q[k] = v
    return q.urlencode()


@register.filter
def hours_total(lines):
    """The sum of the hours of some plan or baseline lines."""
    return sum((Decimal(getattr(r, 'hours', None) or 0) for r in lines), Decimal(0))


@register.filter
def split(value, sep):
    return str(value).split(sep)


@register.filter
def kv(value):
    """An audit value as short readable text."""
    if value in (None, '', {}, []):
        return ''
    if isinstance(value, dict):
        return '; '.join(f'{k.replace("_", " ")}: {kv(v) if isinstance(v, (dict, list)) else v}' for k, v in value.items())
    if isinstance(value, list):
        return ', '.join(str(v) for v in value)
    return str(value)


@register.filter
def sub(a, b):
    return (a or 0) - (b or 0)

