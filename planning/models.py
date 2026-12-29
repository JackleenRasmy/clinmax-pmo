from django.conf import settings
from django.db import models
from django.utils import timezone


class Line(models.Model):
    """Planned hours of one role on one milestone. Used by plans and baselines."""
    order = models.PositiveSmallIntegerField()
    milestone_name = models.CharField(max_length=200)
    start = models.DateField(null=True)
    due = models.DateField(null=True)
    deliverable = models.CharField(max_length=300, blank=True)
    role = models.CharField(max_length=80)
    hours = models.DecimalField(max_digits=8, decimal_places=2, null=True)
    source = models.CharField(max_length=200, blank=True)

    class Meta:
        abstract = True
        ordering = ['order']


class Plan(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'DRAFT', 'Draft'
        SUBMITTED = 'SUBMITTED', 'Waiting for Business Development'
        ACCEPTED = 'ACCEPTED', 'Accepted'
        RETURNED = 'RETURNED', 'Returned'
        REPLACED = 'REPLACED', 'Replaced by a newer version'

    project = models.ForeignKey('projects.Project', on_delete=models.PROTECT, related_name='plans')
    version = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    feasible = models.BooleanField(null=True)
    risks = models.TextField(blank=True)
    assumptions = models.TextField(blank=True)
    dependencies = models.TextField(blank=True)
    document = models.ForeignKey('documents.DocumentVersion', null=True, on_delete=models.PROTECT, related_name='+')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created = models.DateTimeField(default=timezone.now)
    return_reason = models.TextField(blank=True)

    class Meta:
        ordering = ['-version']
        unique_together = [('project', 'version')]

    @property
    def total(self):
        return sum((r.hours or 0 for r in self.lines.all()), 0)


class PlanLine(Line):
    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, related_name='lines')
    weeks = models.PositiveSmallIntegerField('Timeline (weeks)', null=True, blank=True)  # how long the milestone takes

    @property
    def timeline(self):
        return '' if not self.weeks else f'{self.weeks} week' if self.weeks == 1 else f'{self.weeks} weeks'
