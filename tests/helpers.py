"""Builds people and projects for the tests through the real workflow, so the tests cover the same path users take."""
import datetime as dt
import shutil
import tempfile
from decimal import Decimal

from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import Department, Role, User
from core.management.commands.setup_pmo import prepare
from projects import workflow as W
from projects.models import Project, Stage

TMP = tempfile.mkdtemp(prefix='pmo-test-')


FIRST = {'interaction_date': '2026-01-05', 'client_rep': 'Dr Sara Zqx', 'contact_email': 'sara@client.test',
         'rfb_requested': 'yes', 'rfb_due': '2026-02-01', 'deliverables': 'Tables', 'requirements': 'GCP'}


def person(username, *roles, title='Staff'):
    u = User.objects.create(username=username, full_name=username.title() + ' Zqx', title=title, email=f'{username}@example.test',
                            must_change=False)
    u.set_password('Passw0rd123')
    u.save()
    u.roles.set(Role.objects.filter(code__in=roles))
    return User.objects.get(pk=u.pk)


def rows(*items):
    """items: (milestone, start, due, role, hours, user id) -> the posted row format.
    For a plan, due is the timeline in weeks."""
    out = []
    for m, start, due, role, hours, *user in items:
        out.append({'mid': '', 'milestone': m, 'start': str(start), 'due': str(due), 'weeks': str(due),
                    'deliverable': f'{m} output' if m else '', 'role': role,
                    'hours': str(hours), 'user': str(user[0]) if user else '', 'source': ''})
    return out


@override_settings(UPLOAD_DIR=__import__('pathlib').Path(TMP), EMAIL_CONFIGURED=False, REMINDERS_IN_BACKGROUND=False)
class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        prepare()
        cls.dm = Department.objects.get(code='DM')
        cls.admin = person('admin', 'admin', title='IT Administrator')
        cls.bd = person('bd', 'bd', title='BD Manager')
        cls.bdd = person('bdd', 'bd_director', title='BD Director')
        cls.tm = person('tm', 'technical_manager', title='Technical Manager')
        cls.tech = person('tech', 'technical', title='Data Manager')
        cls.fin = person('fin', 'finance', title='Finance Manager')
        cls.pmo = person('pmo', 'pmo', title='Program Manager')
        cls.gm = person('gm', 'deputy_gm', title='Deputy GM')
        cls.mem = person('mem', 'member', title='Data Entry Specialist')
        cls.out = person('out', 'member', title='Data Entry Specialist')

    def refresh(self, p):
        return Project.objects.get(pk=p.pk)

    def day(self, n=0):
        return timezone.localdate() - dt.timedelta(days=n)

    def work(self, p, m, hours='2'):
        """Record some hours on a milestone, as its first assigned person, so it can be completed."""
        a = m.allocations.first()
        W.save_hours(a.user, {(m.pk, a.role, self.day(1)): hours})

    def approve_proposal(self, p):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from documents import storage
        from tests.files import pdf_bytes
        storage.store(self.bd, self.refresh(p), 'PROPOSAL', SimpleUploadedFile('proposal.pdf', pdf_bytes()))
        W.ask_proposal_approval(self.bd, p)
        W.decide_proposal(self.bdd, p, True)

    def to_stage(self, stage):
        """A project moved to the given stage through every real step."""
        u = self
        p = W.create_project(u.bd, 'Asthma registry', 'Nile Pharma')
        W.save_intake(u.bd, p, {**FIRST, 'scope': '12 sites', 'department': u.dm})
        if stage == Stage.INTAKE:
            return self.refresh(p)
        W.submit_intake(u.bd, p)
        if stage == Stage.TECHNICAL:
            return self.refresh(p)
        W.assign_team(u.tm, p, u.tm.pk, [u.tech.pk, u.mem.pk, u.fin.pk])  # Finance on the team, so it can close the finances
        start, due1, due2 = self.day(40).isoformat(), self.day(-20).isoformat(), self.day(-60).isoformat()
        W.save_plan(u.tech, p, rows(('Set-up', '', 4, 'Data Manager', 30), ('', '', '', 'Data Entry', 20),
                                    ('Analysis', '', 4, 'Biostatistician', 40)))
        W.submit_plan(u.tech, p)
        W.decide_plan(u.gm, p, True)  # the Deputy GM approves: the project moves to Proposal
        if stage == Stage.PROPOSAL:
            return self.refresh(p)
        self.approve_proposal(p)
        W.save_submission(u.bd, p, {'submitted': 'yes', 'submitted_on': self.day(45).isoformat(), 'next_follow_up': ''})
        W.send_proposal(u.bd, p)
        if stage == Stage.AWARD:
            return self.refresh(p)
        W.decide(u.bd, p, 'yes', self.day(42).isoformat(), 'WO-1', '')
        if stage == Stage.BASELINE:
            return self.refresh(p)
        p = self.refresh(p)
        b = p.baselines.get(status='DRAFT')
        W.save_baseline(u.tm, p, rows(('Set-up', start, due1, 'Data Manager', 30, u.tech.pk), ('', '', '', 'Data Entry', 20, u.mem.pk),
                                      ('Analysis', due1, due2, 'Biostatistician', 40, u.tech.pk)))
        W.submit_baseline(u.tm, p)
        W.decide_baseline(u.gm, p, True)
        return self.refresh(p)
