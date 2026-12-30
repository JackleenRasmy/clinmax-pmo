"""Builds the route rows: one station per stage, in the states the approved design uses."""
from projects.models import TEAM, Project, Stage

NAMES = [s.label for s in Stage]  # indexed by stage number (Plan Check keeps its number, but is no longer used)
SHOWN = [s.value for s in Stage if s != Stage.PLAN_CHECK]  # the stations on the route


def next_stage(s):
    """The stage after s on the route (Technical Review goes straight to Proposal)."""
    return SHOWN[SHOWN.index(s) + 1] if s in SHOWN and s != SHOWN[-1] else None


def state(p, fig):
    if p.status == Project.Status.NOT_AWARDED:
        return 'na'
    if p.stage == Stage.CLOSED:
        return 'ok'
    if p.status != Project.Status.ACTIVE or (fig and fig.alert):
        return 'bad'
    return 'go'


def waiting(p, fig):
    if p.status == Project.Status.NOT_AWARDED:
        return p.status_reason[:60] or 'Not awarded'
    if p.status == Project.Status.ON_HOLD:
        return 'On hold: ' + p.status_reason[:50]
    if p.status == Project.Status.TERMINATED:
        return 'Terminated'
    s = p.stage
    if s == Stage.INTAKE:
        return 'Intake being prepared'
    if s == Stage.TECHNICAL:
        if p.plans.filter(status='SUBMITTED').exists():
            return 'Plan approval (Deputy GM)'
        return 'Team not assigned' if not p.technical_manager_id else 'Operational Plan in preparation'
    if s == Stage.PROPOSAL:
        if p.proposal_review == 'WAITING':
            return 'Proposal approval (BD Director)'
        return 'Proposal in preparation'
    if s == Stage.AWARD:
        return 'Client decision'
    if s == Stage.BASELINE:
        b = p.baselines.filter(status='SUBMITTED').exists()
        return 'Baseline approval' if b else 'Baseline in preparation'
    if s == Stage.EXECUTION:
        if fig.late:
            return 'Milestone overdue'
        if fig.at_risk or fig.alert:
            return 'Hours at risk'
        return 'Milestones in progress'
    if s == Stage.CLOSEOUT:
        c = p.closeout
        left = [t for t, done in (('Technical', c.technical_at), ('Financial', c.financial_at)) if not done]
        return ' and '.join(left) + ' closeout' if left else 'Ready to close'
    return 'Complete'


def cells(p, fig, selected=None):
    """[{state, title, left, right, idx, link}] for the nine stations of one project."""
    st, end = state(p, fig), 4 if p.status == Project.Status.NOT_AWARDED else 8
    out = []
    for i in SHOWN:
        name = NAMES[i]
        if p.status == Project.Status.NOT_AWARDED and i == 4:
            c, t = 'na', 'Not awarded'
        elif i < p.stage or p.stage == Stage.CLOSED:
            c, t = 'ok', 'Completed'
        elif i == p.stage:
            c, t = st, ('Needs attention: ' if st == 'bad' else 'In progress: ') + waiting(p, fig)
        else:
            c, t = '', 'Not reached'
        left = 'x' if i == 0 else 'd' if i <= p.stage else ('x' if i > end else '')
        right = 'x' if i == 8 or i >= end and p.status == Project.Status.NOT_AWARDED else 'd' if i < p.stage else ''
        out.append({'state': c, 'title': f'{name}: {t}', 'left': left, 'right': right, 'idx': i, 'name': name,
                    'team': TEAM[i], 'reached': i <= p.stage, 'blank': i > end, 'sel': selected == i})
    return out


def header(counts):
    return [{'idx': i, 'name': NAMES[i], 'team': TEAM[i], 'count': counts.get(i, 0), 'left': 'x' if i == 0 else 'm',
             'right': 'x' if i == 8 else 'm'} for i in SHOWN]
