from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

USER = settings.AUTH_USER_MODEL


class Milestone(models.Model):
    class Status(models.TextChoices):
        NOT_STARTED = 'NOT_STARTED', 'Not Started'
        IN_PROGRESS = 'IN_PROGRESS', 'In Progress'
        ON_HOLD = 'ON_HOLD', 'On Hold'
        COMPLETED = 'COMPLETED', 'Completed'

    project = models.ForeignKey('projects.Project', on_delete=models.PROTECT, related_name='milestones')
    order = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=200)
    start = models.DateField(null=True)
    due = models.DateField()
    deliverable = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.NOT_STARTED, db_index=True)
    progress = models.PositiveSmallIntegerField(default=0)
    completed_on = models.DateField(null=True, blank=True)
    completion_note = models.TextField(blank=True)
    active = models.BooleanField(default=True)  # False when an approved revision removed it

    class Meta:
        ordering = ['order', 'id']
        constraints = [models.CheckConstraint(condition=Q(progress__lte=100), name='progress_max_100')]

    @property
    def done(self):
        return self.status == self.Status.COMPLETED


class Deliverable(models.Model):
    """One deliverable of a milestone, with its own progress. Each weighs 100 / the number of the milestone's
    deliverables, so the milestone's progress is the average of its deliverables' progress."""
    milestone = models.ForeignKey(Milestone, on_delete=models.CASCADE, related_name='deliverables')
    order = models.PositiveSmallIntegerField(default=0)
    name = models.CharField(max_length=300)
    start = models.DateField(null=True, blank=True)
    due = models.DateField(null=True, blank=True)
    progress = models.PositiveSmallIntegerField(default=0)
    done = models.BooleanField(default=False)  # progress 100
    done_on = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return self.name


def progress_of(milestone):
    """(progress %, weight % of one deliverable), or None when the milestone has no deliverables."""
    items = list(milestone.deliverables.all())
    if not items:
        return None
    weight = 100 / len(items)
    value = (Decimal(sum(d.progress for d in items)) / len(items)).quantize(Decimal(1), ROUND_HALF_UP)  # 62.5 -> 63
    return int(value), weight


class Allocation(models.Model):
    """Planned hours in force, copied from the approved baseline."""
    milestone = models.ForeignKey(Milestone, on_delete=models.CASCADE, related_name='allocations')
    role = models.CharField(max_length=80)
    user = models.ForeignKey(USER, on_delete=models.PROTECT, related_name='allocations')
    hours = models.DecimalField(max_digits=8, decimal_places=2)

    class Meta:
        ordering = ['id']
        unique_together = [('milestone', 'role', 'user')]


class HourEntry(models.Model):
    milestone = models.ForeignKey(Milestone, on_delete=models.PROTECT, related_name='entries')
    # The deliverable the hours were worked on; empty for hours recorded before deliverables, or on a removed one.
    deliverable = models.ForeignKey(Deliverable, null=True, blank=True, on_delete=models.SET_NULL, related_name='entries')
    user = models.ForeignKey(USER, on_delete=models.PROTECT, related_name='entries')
    role = models.CharField(max_length=80)
    date = models.DateField(db_index=True)
    hours = models.DecimalField(max_digits=4, decimal_places=2)
    activity = models.CharField(max_length=60, blank=True)
    description = models.CharField(max_length=300, blank=True)
    change_request = models.BooleanField(default=False)  # saved as part of a change request
    created = models.DateTimeField(default=timezone.now)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['date', 'id']
        unique_together = [('milestone', 'deliverable', 'user', 'role', 'date')]
        constraints = [models.CheckConstraint(condition=Q(hours__gte=0, hours__lte=24), name='hours_0_24')]
