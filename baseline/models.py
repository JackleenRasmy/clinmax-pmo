from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from planning.models import Line


class Baseline(models.Model):
    """A version of the agreed plan. Approved versions are never edited; a change is a new version."""
    class Status(models.TextChoices):
        DRAFT = 'DRAFT', 'Draft'
        SUBMITTED = 'SUBMITTED', 'Waiting'
        APPROVED = 'APPROVED', 'Approved'
        REJECTED = 'REJECTED', 'Rejected'
        SUPERSEDED = 'SUPERSEDED', 'Replaced'
        ADDED = 'ADDED', 'Added'  # an approved milestone addition: its lines were added to the baseline in force

    class Kind(models.TextChoices):
        VERSION = 'VERSION', 'Baseline version'
        ADD = 'ADD', 'Milestone addition'  # only the new milestones, added after the earlier ones are completed

    OPEN = ('DRAFT', 'SUBMITTED')
    project = models.ForeignKey('projects.Project', on_delete=models.PROTECT, related_name='baselines')
    version = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.VERSION)
    reason = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created = models.DateTimeField(default=timezone.now)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')
    submitted_at = models.DateTimeField(null=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')
    decided_at = models.DateTimeField(null=True)
    decision_note = models.TextField(blank=True)
    document = models.ForeignKey('documents.DocumentVersion', null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    extra = models.JSONField(default=dict, blank=True)  # sections of the Baseline & Kick-off Pack (RACI, risks, plan)

    class Meta:
        ordering = ['-version']
        unique_together = [('project', 'version')]
        constraints = [
            models.UniqueConstraint(fields=['project'], condition=Q(status__in=('DRAFT', 'SUBMITTED')), name='one_open_baseline'),
            models.UniqueConstraint(fields=['project'], condition=Q(status='APPROVED'), name='one_approved_baseline')]

    @property
    def is_addition(self):
        return self.kind == self.Kind.ADD

    @property
    def names(self):
        return list(dict.fromkeys(r.milestone_name for r in self.lines.all()))

    @property
    def total(self):
        return sum((r.hours or 0 for r in self.lines.all()), 0)


class BaselineLine(Line):
    baseline = models.ForeignKey(Baseline, on_delete=models.CASCADE, related_name='lines')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')
    milestone = models.ForeignKey('execution.Milestone', null=True, on_delete=models.PROTECT, related_name='+')
