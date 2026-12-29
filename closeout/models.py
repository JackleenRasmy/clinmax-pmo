from django.conf import settings
from django.db import models

TECHNICAL = [('milestones', 'All milestones completed'), ('deliverables', 'All deliverables confirmed'),
             ('documents', 'Final documents uploaded')]
FINANCIAL = [('hours', 'Hours reviewed'), ('costs', 'Costs reviewed'), ('reconciled', 'Reconciled')]


class Closeout(models.Model):
    project = models.OneToOneField('projects.Project', on_delete=models.PROTECT, related_name='closeout')
    started_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    started_at = models.DateTimeField(auto_now_add=True)
    technical_note = models.TextField(blank=True)
    technical_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')
    technical_at = models.DateTimeField(null=True)
    financial_status = models.CharField(max_length=200, blank=True)
    financial_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')
    financial_at = models.DateTimeField(null=True)
