"""Reads and checks the milestone / role / hours rows posted by the plan, baseline and review screens."""
import datetime as dt
from decimal import Decimal, InvalidOperation

from core.errors import RuleError

KEYS = ('mid', 'milestone', 'start', 'due', 'weeks', 'deliverable', 'role', 'hours', 'user', 'source')


def number(text, label, problems, maximum=99999999):
    text = str(text or '').replace(',', '').strip()
    if not text:
        return None
    try:
        value = Decimal(text)
        if not value.is_finite() or value < 0 or value > maximum:
            raise InvalidOperation
        return value.quantize(Decimal('0.01'))
    except InvalidOperation:
        problems.append(f'{label}: "{text[:30]}" is not a valid number.')
        return None


def date(text, label, problems):
    text = str(text or '').strip()
    if not text:
        return None
    try:
        value = dt.date.fromisoformat(text)
        if not 2000 <= value.year <= 2100:
            raise ValueError
        return value
    except ValueError:
        problems.append(f'{label}: "{text[:30]}" is not a valid date.')
        return None


def week(text, label, problems):
    text = str(text or '').strip()
    if not text:
        return None
    if not text.isdigit() or not 1 <= int(text) <= 520:
        problems.append(f'{label}: "{text[:30]}" is not a number of weeks (1 to 520).')
        return None
    return int(text)


def posted(post):
    """The rows exactly as typed, so a rejected form can be shown again without losing anything."""
    cols = {k: post.getlist('r_' + k) for k in KEYS}
    n = max((len(v) for v in cols.values()), default=0)
    rows = [{k: (cols[k][i].strip() if i < len(cols[k]) else '') for k in KEYS} for i in range(n)]
    for r in rows:
        r.setdefault('weeks', '')
    return [r for r in rows if r['milestone'] or r['role'] or r['hours'] or r['deliverable']]


def clean(rows, weeks=False):
    """Typed rows -> values. A row without a milestone name belongs to the milestone above it, and a row without a
    deliverable belongs to the deliverable above it (one milestone can have several deliverables).
    Each deliverable has its own timeline: weeks in the plan (weeks=True), start and due dates in the baseline."""
    problems, out, head, seen, deliverable, span, start, due = [], [], None, set(), '', None, None, None
    for i, r in enumerate(rows, 1):
        label = f'Row {i}'
        if r['milestone'] and (head is None or r['milestone'].casefold() != head['milestone_name'].casefold()):
            head = {'milestone_name': r['milestone'][:200], 'mid': r['mid']}
            deliverable, span, start, due, starts = '', None, None, None, True
            if any(o['milestone_name'].casefold() == head['milestone_name'].casefold() for o in out):
                problems.append(f'{label}: milestone "{head["milestone_name"]}" appears twice. Keep its roles together.')
        else:
            starts = bool(r['deliverable'])
        if head is not None and starts:  # a new deliverable: its timeline is typed on this row
            if weeks:
                span = week(r.get('weeks'), label + ', timeline', problems)
            else:
                start, due = date(r['start'], label + ', start', problems), date(r['due'], label + ', due', problems)
                if start and due and due < start:
                    problems.append(f'{label}: the due date is before the start date.')
        if head is None:
            problems.append(f'{label}: write the milestone name.')
            continue
        if r['deliverable']:
            deliverable = r['deliverable'][:300]
        if not r['role']:
            problems.append(f'{label}: write the role.')
        key = (head['milestone_name'].casefold(), deliverable.casefold(), r['role'].casefold(), r['user'])
        if r['role'] and r['user'] and key in seen:
            problems.append(f'{label}: the same person is listed twice in this role for "{deliverable or head["milestone_name"]}".')
        seen.add(key)
        out.append({**head, 'deliverable': deliverable, 'weeks': span, 'start': start, 'due': due, 'role': r['role'][:80], 'hours': number(r['hours'], label + ', hours', problems, 999999),
                    'user': r['user'], 'source': r['source'][:200], 'order': i})
    if problems:
        raise RuleError(*problems)
    return out


def gaps(lines):
    """What a set of saved lines still needs before it can be submitted."""
    if not lines:
        return ['Add at least one milestone with its roles and hours.']
    out = []
    names = []
    for r in lines:
        if not r.hours:
            out.append(f'{r.milestone_name}, {r.role}: planned hours are missing.')
        key = (r.milestone_name, r.deliverable)
        if key not in names:
            names.append(key)
            if not (r.start and r.due):
                out.append(f'{r.milestone_name}, {r.deliverable or "deliverable"}: start and due dates are needed.')
    return out


def plan_gaps(lines):
    """What an Operational Plan still needs before it can be submitted."""
    if not lines:
        return ['Add at least one milestone with its deliverables, roles and hours.']
    out, names = [], []
    for r in lines:
        if not r.hours:
            out.append(f'{r.milestone_name}, {r.role}: planned hours are missing.')
        key = (r.milestone_name, r.deliverable)
        if key not in names:
            names.append(key)
            if not r.weeks:
                out.append(f'{r.milestone_name}, {r.deliverable or "deliverable"}: the timeline (number of weeks) is needed.')
    return out


def deliverable_dates(lines, day):
    """{(milestone, deliverable): (start, due)}: the plan's weeks as dates. Deliverables follow each other from the award date."""
    out, cursor = {}, day
    for r in lines:
        key = (r.milestone_name, r.deliverable)
        if key in out:
            continue
        if r.weeks:
            out[key] = (cursor, cursor + dt.timedelta(weeks=r.weeks, days=-1))
            cursor += dt.timedelta(weeks=r.weeks)
        else:
            out[key] = (r.start, r.due)
    return out


def milestone_weeks(lines):
    """{milestone: weeks}: the timelines of a milestone's deliverables, one after the other."""
    out, seen = {}, set()
    for r in lines:
        out.setdefault(r.milestone_name, 0)
        if (r.milestone_name, r.deliverable) not in seen:
            seen.add((r.milestone_name, r.deliverable))
            out[r.milestone_name] += r.weeks or 0
    return out


def deliverables(lines):
    """The different deliverables of one milestone's lines, in order."""
    return list(dict.fromkeys(r.deliverable for r in lines if r.deliverable))


def F(n):
    """A number without needless decimals: 12, 12.5."""
    text = f'{Decimal(n):f}'
    return text.rstrip('0').rstrip('.') if '.' in text else text
