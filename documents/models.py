from django.conf import settings
from django.db import models
from django.utils import timezone


class Document(models.Model):
    class Kind(models.TextChoices):
        INTAKE = 'INTAKE', 'Intake document'
        PLAN = 'PLAN', 'Operational Plan'
        PROPOSAL = 'PROPOSAL', 'Financial Proposal'
        AWARD = 'AWARD', 'Work Order'
        BASELINE = 'BASELINE', 'Baseline & Kick-off Pack'
        CLOSEOUT = 'CLOSEOUT', 'Technical closeout document'
        CLOSEFIN = 'CLOSEFIN', 'Financial closeout document'
        OTHER = 'OTHER', 'Other'

    project = models.ForeignKey('projects.Project', on_delete=models.PROTECT, related_name='documents')
    kind = models.CharField(max_length=10, choices=Kind.choices)
    stage = models.PositiveSmallIntegerField()
    has_money = models.BooleanField(default=False)  # opened only by people who may see money
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['id']

    @property
    def latest(self):
        return self.versions.order_by('-number').first()


class DocumentVersion(models.Model):
    """One uploaded original. The stored file and what was read from it are never changed afterwards."""
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name='versions')
    number = models.PositiveSmallIntegerField()
    original_name = models.CharField(max_length=200)
    stored_name = models.CharField(max_length=80, unique=True)
    extension = models.CharField(max_length=6)
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    uploaded_at = models.DateTimeField(default=timezone.now)
    # Kept for files read by earlier versions of the system; nothing is read from attachments any more.
    extracted = models.JSONField(null=True, blank=True)
    reviewed = models.JSONField(null=True, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['document', '-number']
        unique_together = [('document', 'number')]

