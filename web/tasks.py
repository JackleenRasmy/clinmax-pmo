"""The 'My tasks' list: what each person should do next, built from the same rules the workflow enforces."""
from baseline.models import Baseline
from projects import workflow as W
from projects.access import may_act
from projects.models import Project, Stage


def tasks(u, projects, figs):
    out = []
    add = lambda p, tab, title, text, link='Open': out.append({'p': p, 'tab': tab, 'title': title, 'text': text, 'link': link})
    for p in projects:
        if p.status != Project.Status.ACTIVE:
            continue
        s, fig = p.stage, figs.get(p.pk)
        if s == Stage.INTAKE and may_act(u, p, 'intake.edit'):
            add(p, 0, 'Complete the intake', 'Fill in the intake details, then submit to Technical.')
        elif s == Stage.TECHNICAL and not p.technical_manager_id and may_act(u, p, 'team.assign'):
            add(p, 1, 'Assign technical team', 'The intake was submitted. Work starts when a team is assigned.')
        elif s == Stage.TECHNICAL and p.plans.filter(status='SUBMITTED').exists():
            if may_act(u, p, 'plan.approve'):
                add(p, 1, 'Approve the Operational Plan', 'Approve it, or return it to Technical with the reason.')
        elif s == Stage.TECHNICAL and p.technical_manager_id and may_act(u, p, 'plan.edit'):
            add(p, 1, 'Prepare the Operational Plan', 'Type the milestones with hours per role, then submit it to the Deputy GM.')
        elif s == Stage.PROPOSAL and p.proposal_review == 'WAITING':
            if may_act(u, p, 'proposal.approve'):
                add(p, 3, 'Approve the Proposal', 'Approve it, or return it to Business Development with the reason.')
        elif s == Stage.PROPOSAL and may_act(u, p, 'proposal.edit'):
            add(p, 3, 'Prepare the Proposal', 'Upload the proposal and send it to the BD Director.' if p.proposal_review != 'APPROVED'
                else 'Approved. Record when it was submitted to the client.')
        elif s == Stage.AWARD and may_act(u, p, 'proposal.decide'):
            add(p, 4, 'Record client decision', 'Record whether the client awarded the project, and the date.')
        elif s in (Stage.BASELINE, Stage.EXECUTION):
            b = p.baselines.filter(status__in=Baseline.OPEN).first()
            if b and b.status == 'SUBMITTED' and may_act(u, p, 'baseline.approve') and W.may_approve(u, p) and u.pk not in (b.submitted_by_id, b.created_by_id):
                add(p, 5, f'Approve baseline version {b.version}', b.reason or 'A baseline is waiting for your decision.')
            elif b and b.status == 'DRAFT' and may_act(u, p, 'baseline.edit'):
                add(p, 5, f'Complete baseline version {b.version}', 'Assign a person to every role, then submit for approval.')
        if s == Stage.EXECUTION and fig and may_act(u, p, 'milestone.update'):
            for m in fig.milestones:
                if m.late:
                    add(p, 6, f'Review {m.m.name}', f'It is {m.days_late} days late.')
                elif m.at_risk:
                    add(p, 6, f'Review {m.m.name}', f'{m.used}% of its hours are used at {m.m.progress}% progress.')
            if fig.done and may_act(u, p, 'closeout.start'):
                add(p, 6, 'Move to closeout', 'All milestones are completed.')
        if s == Stage.CLOSEOUT:
            c = p.closeout
            if not c.technical_at and may_act(u, p, 'closeout.technical'):
                add(p, 7, 'Complete technical closeout', 'Confirm deliverables and final documents.')
            if not c.financial_at and may_act(u, p, 'closeout.financial'):
                add(p, 7, 'Complete financial closeout', 'Review the hours, then confirm the final status.')
            if c.technical_at and c.financial_at and may_act(u, p, 'project.close'):
                add(p, 7, 'Close the project', 'Both closeouts are complete.')
    return out[:12]
