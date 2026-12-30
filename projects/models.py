from django.conf import settings
from django.db import models
from django.utils import timezone

USER = settings.AUTH_USER_MODEL


class Stage(models.IntegerChoices):
    INTAKE = 0, 'Intake'
    TECHNICAL = 1, 'Technical Review'
    PLAN_CHECK = 2, 'Plan Check'
    PROPOSAL = 3, 'Proposal'
    AWARD = 4, 'Award'
    BASELINE = 5, 'Baseline'
    EXECUTION = 6, 'Execution'
    CLOSEOUT = 7, 'Closeout'
    CLOSED = 8, 'Closed'


# Who holds the project at each stage.
TEAM = ['Business Dev', 'Technical', 'Business Dev', 'Business Dev', 'Business Dev', 'PMO', 'Technical',
        'Technical, Finance', 'PMO']


class Project(models.Model):
    class Status(models.TextChoices):
        ACTIVE = 'ACTIVE', 'Active'
        ON_HOLD = 'ON_HOLD', 'On hold'
        NOT_AWARDED = 'NOT_AWARDED', 'Not awarded'
        TERMINATED = 'TERMINATED', 'Terminated'

    code = models.CharField(max_length=60, unique=True)
    name = models.CharField(max_length=200)
    client = models.CharField(max_length=150, blank=True, db_index=True)
    department = models.ForeignKey('accounts.Department', null=True, blank=True, on_delete=models.PROTECT)
    # Changed only by projects.workflow.
    stage = models.PositiveSmallIntegerField(choices=Stage.choices, default=Stage.INTAKE, db_index=True)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    status_reason = models.TextField(blank=True)

    objective = models.TextField(blank=True)
    scope = models.TextField(blank=True)
    deliverables = models.TextField(blank=True)
    requirements = models.TextField(blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    contact = models.CharField(max_length=300, blank=True)
    notes = models.TextField(blank=True)
    # First Interaction
    interaction_date = models.DateField(null=True, blank=True)
    client_rep = models.CharField('Client representative', max_length=150, blank=True)
    contact_phone = models.CharField(max_length=40, blank=True)
    contact_email = models.CharField(max_length=200, blank=True)
    rfb_requested = models.BooleanField('RFB requested', null=True, blank=True)
    rfb_due = models.DateField('RFB due date', null=True, blank=True)
    # Proposal
    proposal_submitted = models.BooleanField('Submitted by Business Development', null=True, blank=True)
    proposal_submitted_on = models.DateField('Submission date', null=True, blank=True)
    next_follow_up = models.DateField('Next follow-up date', null=True, blank=True)
    follow_up_reminded = models.DateField(null=True, blank=True)  # the follow-up date a reminder was already sent for
    # The BD Director approves the proposal before it goes to the client.
    proposal_review = models.CharField(max_length=10, blank=True, choices=[
        ('', 'Not sent for approval'), ('WAITING', 'Waiting for the BD Director'), ('APPROVED', 'Approved by the BD Director'),
        ('RETURNED', 'Returned by the BD Director')])
    proposal_review_note = models.TextField(blank=True)
    proposal_reviewed_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    proposal_reviewed_at = models.DateTimeField(null=True, blank=True)
    change_request = models.TextField('Change Request', blank=True)  # free text written during Execution
    sources = models.JSONField(default=dict, blank=True)  # field -> where the value came from
    intake_extra = models.JSONField(default=dict, blank=True)  # sections of the ClinMax intake form (sponsor, safety, questions)

    bd_owner = models.ForeignKey(USER, null=True, on_delete=models.PROTECT, related_name='+')
    technical_manager = models.ForeignKey(USER, null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    reference = models.CharField('Signed WO or PO reference', max_length=80, blank=True)
    decision_date = models.DateField(null=True, blank=True)
    approved_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)  # money
    created = models.DateTimeField(default=timezone.now)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-stage', 'name']

    def __str__(self):
        return self.name

    @property
    def is_open(self):
        return self.status == self.Status.ACTIVE and self.stage < Stage.CLOSED

    @property
    def stage_name(self):
        return Stage(self.stage).label


class Membership(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(USER, on_delete=models.PROTECT, related_name='memberships')

    class Meta:
        unique_together = [('project', 'user')]
