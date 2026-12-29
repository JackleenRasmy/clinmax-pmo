from django.conf import settings
from django.db import models
from django.utils import timezone


class AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kw):
        raise TypeError('Audit records cannot be changed')

    def delete(self):
        raise TypeError('Audit records cannot be deleted')

    def bulk_update(self, *a, **kw):
        raise TypeError('Audit records cannot be changed')


class AuditEvent(models.Model):
    """Append-only record of who did what, with the previous and new value."""
    at = models.DateTimeField(default=timezone.now, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')
    username = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=60, db_index=True)
    summary = models.CharField(max_length=500, blank=True)
    old = models.JSONField(null=True, blank=True)
    new = models.JSONField(null=True, blank=True)
    reason = models.TextField(blank=True)
    project = models.ForeignKey('projects.Project', null=True, on_delete=models.PROTECT, related_name='audit')
    milestone = models.ForeignKey('execution.Milestone', null=True, on_delete=models.PROTECT, related_name='+')
    document = models.ForeignKey('documents.Document', null=True, on_delete=models.PROTECT, related_name='+')
    # Holds amounts: shown only to people who may see money.
    has_money = models.BooleanField(default=False)
    ip = models.GenericIPAddressField(null=True)

    objects = AppendOnlyQuerySet.as_manager()

    class Meta:
        ordering = ['-at', '-id']

    def save(self, *a, **kw):
        if self.pk:
            raise TypeError('Audit records cannot be changed')
        super().save(*a, **kw)

    def delete(self, *a, **kw):
        raise TypeError('Audit records cannot be deleted')


class Settings(models.Model):
    """Single row of thresholds used by the monitoring rules."""
    at_risk_pct = models.PositiveSmallIntegerField('At risk when hours used reach (%)', default=80)
    progress_gap = models.PositiveSmallIntegerField('At risk when hours used run ahead of progress by (points)', default=15)
    deviation_pct = models.PositiveSmallIntegerField('Significant project deviation (%)', default=10)
    max_daily_hours = models.DecimalField('Maximum hours per person per day', max_digits=4, decimal_places=1, default=24)

    @classmethod
    def get(cls):
        return cls.objects.get_or_create(pk=1)[0]


class NotificationRule(models.Model):
    """Who is told about an event. The events the lifecycle depends on cannot be switched off."""
    event = models.CharField(max_length=40, unique=True)
    label = models.CharField(max_length=120)
    enabled = models.BooleanField(default=True)
    mandatory = models.BooleanField(default=False)
    roles = models.ManyToManyField('accounts.Role', blank=True)
    extra_emails = models.TextField('Extra addresses (comma separated)', blank=True)

    class Meta:
        ordering = ['id']


class Notification(models.Model):
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Waiting to send'
        SENT = 'SENT', 'Sent'
        FAILED = 'FAILED', 'Failed'
        HELD = 'HELD', 'Held (e-mail not configured)'
        NO_RECIPIENT = 'NO_RECIPIENT', 'No recipient found'

    event = models.CharField(max_length=40)
    project = models.ForeignKey('projects.Project', null=True, on_delete=models.PROTECT, related_name='notifications')
    milestone = models.ForeignKey('execution.Milestone', null=True, on_delete=models.PROTECT, related_name='notifications')
    recipients = models.JSONField(default=list)
    subject = models.CharField(max_length=250)
    body = models.TextField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt = models.DateTimeField(default=timezone.now)
    last_error = models.CharField(max_length=300, blank=True)
    created = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created', '-id']

    @property
    def resendable(self):
        return self.status in ('FAILED', 'HELD', 'NO_RECIPIENT') and not self.event.startswith('account_')
