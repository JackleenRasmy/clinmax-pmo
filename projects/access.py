"""Which projects a person can open, and whether they may act on one.

People see the projects they are assigned to: as the Business Development owner, as the Technical Manager, or as a
team member. Roles with 'See every project' (Admin, PMO and Deputy GM by default) see all projects. Roles with 'See new
intakes waiting for a technical manager' also see those intakes, but can only assign the team until they are assigned.
The two broader permissions (every submitted project, every project from the proposal on) still work if an
administrator gives them to a role, but no role has them by default."""
from django.db.models import Q

from core.errors import AccessDenied

from .models import Project, Stage

WAITING = Q(stage=Stage.TECHNICAL, technical_manager__isnull=True)  # a submitted intake nobody has picked up yet


def assigned_q(user):
    return Q(memberships__user=user) | Q(technical_manager=user) | Q(bd_owner=user)


def visible(user):
    if user.has('projects.view_all'):
        return Project.objects.all()
    q = assigned_q(user)
    if user.has('projects.view_submitted'):
        q |= Q(stage__gte=Stage.TECHNICAL)
    if user.has('projects.view_queue'):
        q |= WAITING
    if user.has('projects.view_financial'):
        q |= Q(stage__gte=Stage.PROPOSAL)
    return Project.objects.filter(q).distinct()


def is_assigned(user, project):
    return Project.objects.filter(assigned_q(user), pk=project.pk).exists()


def may_act(user, project, perm):
    """The role must allow the action, and the person must see the project. Someone who sees a waiting intake only
    through the queue can assign its team, and nothing else, until they are on it."""
    if not user.has(perm) or not visible(user).filter(pk=project.pk).exists():
        return False
    if user.has('projects.view_all') or user.has('projects.view_submitted') or is_assigned(user, project):
        return True
    if user.has('projects.view_financial') and project.stage >= Stage.PROPOSAL:
        return perm.split('.')[0] in ('finance', 'closeout', 'proposal')
    return perm == 'team.assign'


def require(user, project, perm):
    if not may_act(user, project, perm):
        raise AccessDenied('Your role does not allow this action on this project.')
