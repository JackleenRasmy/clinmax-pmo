from django.conf import settings
from django.db import models
from django.utils import timezone


class Rate(models.Model):
    """Hourly cost of a role from a date on. New rates never change the cost of earlier work."""
    role = models.CharField(max_length=80)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    valid_from = models.DateField()

    class Meta:
        ordering = ['role', '-valid_from']
        unique_together = [('role', 'valid_from')]


class Proposal(models.Model):
    project = models.ForeignKey('projects.Project', on_delete=models.PROTECT, related_name='proposals')
    version = models.PositiveSmallIntegerField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, default='USD')
    valid_until = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    document = models.ForeignKey('documents.DocumentVersion', null=True, on_delete=models.PROTECT, related_name='+')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created = models.DateTimeField(default=timezone.now)
    sent_on = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ['-version']
        unique_together = [('project', 'version')]

    @property
    def hours(self):
        """Total proposed hours, or None when the proposal does not state hours."""
        rows = [r.hours for r in self.lines.all() if r.hours is not None]
        return sum(rows) if rows else None


class ProposalLine(models.Model):
    proposal = models.ForeignKey(Proposal, on_delete=models.CASCADE, related_name='lines')
    role = models.CharField(max_length=80)
    hours = models.DecimalField(max_digits=8, decimal_places=2, null=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2, null=True)

    class Meta:
        ordering = ['id']


class OtherCost(models.Model):
    project = models.ForeignKey('projects.Project', on_delete=models.PROTECT, related_name='other_costs')
    label = models.CharField(max_length=150)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    date = models.DateField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')

    class Meta:
        ordering = ['date', 'id']
