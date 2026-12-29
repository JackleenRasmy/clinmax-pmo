"""Fills an EMPTY database with sample people and projects in every stage, built through the real workflow.
For trying the system and for training only. It refuses to run when projects already exist."""
import datetime as dt
import secrets
import string

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import Department, Role, User
from execution.models import Milestone
from finance.models import Rate
from projects import workflow as W
from projects.models import Project, Stage

from .setup_pmo import prepare

PEOPLE = [('mona', 'Mona Adel', 'IT Administrator', ['admin']), ('karim', 'Karim Samir', 'BD Manager', ['bd']),
          ('hala', 'Hala Nabil', 'Technical Manager', ['technical_manager']), ('omar', 'Omar Fathy', 'Data Operations Manager', ['technical']),
          ('dina', 'Dina Raouf', 'Finance Manager', ['finance']), ('yara', 'Yara Helmy', 'Program Manager', ['pmo']),
          ('sherif', 'Sherif Lotfy', 'Deputy GM', ['deputy_gm']), ('salma', 'Salma Aziz', 'Data Entry Specialist', ['member']),
          ('laila', 'Laila Hany', 'Medical Writer', ['member']), ('nour', 'Nour Sabry', 'Biostatistician', ['technical']),
          ('tarek', 'Tarek Amin', 'Medical Reviewer', ['member'])]
RATES = {'Data Manager': 45, 'Data Entry': 18, 'Biostatistician': 60, 'Medical Reviewer': 70, 'Medical Writer': 50}


class Command(BaseCommand):
    help = 'Fill an empty database with sample projects (training and trial only)'

    def handle(self, *a, **o):
        if Project.objects.exists():
            raise CommandError('The database already has projects. Sample data is only added to an empty database.')
        with transaction.atomic():
            pw = self.build()
        self.stdout.write(self.style.WARNING(f'Sample users: {", ".join(u for u, *_ in PEOPLE)}. Shared password: {pw}'))
        self.stdout.write('Use them for trying the system only; remove them before real use.')

    def d(self, days):
        return (timezone.localdate() - dt.timedelta(days=days)).isoformat()

    def build(self):
        prepare()
        pw = ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(10)) + '4x'
        u = {}
        for username, name, title, roles in PEOPLE:
            x = User.objects.create(username=username, full_name=name, title=title, email=f'{username}@example.invalid', must_change=False)
            x.set_password(pw)
            x.save()
            x.roles.set(Role.objects.filter(code__in=roles))
            u[username] = User.objects.get(pk=x.pk)
        self.u = u
        for role, rate in RATES.items():
            Rate.objects.create(role=role, amount=rate, valid_from=timezone.localdate() - dt.timedelta(days=400))

        dep = {x.code: x for x in Department.objects.all()}
        plan_a = [('Database set-up', 80, 55, 'Validated study database', [('Data Manager', 'omar', 30), ('Data Entry', 'salma', 20)]),
                  ('Data management', 52, -21, 'Clean, locked dataset', [('Data Manager', 'omar', 40), ('Data Entry', 'salma', 50), ('Data Entry', 'laila', 30)]),
                  ('Statistical analysis', -24, -49, 'Statistical report', [('Biostatistician', 'nour', 30)]),
                  ('Medical review', -52, -63, 'Signed review memo', [('Medical Reviewer', 'tarek', 20)])]
        p = self.project('Asthma patient registry', 'Nile Pharma (sample)', dep['DM'], plan_a, 21500, award=90)
        self.hours(p, {'Database set-up': {'omar': 28, 'salma': 22}, 'Data management': {'omar': 31, 'salma': 46, 'laila': 27}})
        self.done(p, 'Database set-up', 57)
        self.progress(p, 'Data management', 60)

        plan_b = [('Literature search', 102, 77, 'Search log and list', [('Medical Writer', 'laila', 40)]),
                  ('Draft report', 74, 7, 'First full draft', [('Medical Writer', 'laila', 70), ('Medical Reviewer', 'tarek', 16)]),
                  ('Final report', 4, -28, 'Approved final report', [('Medical Writer', 'laila', 30), ('Biostatistician', 'nour', 12)])]
        p = self.project('Cardiology evidence report', 'Delta Health (sample)', dep['MW'], plan_b, 14800, award=105)
        self.hours(p, {'Literature search': {'laila': 47}, 'Draft report': {'laila': 81, 'tarek': 9}})
        self.done(p, 'Literature search', 73)
        self.progress(p, 'Draft report', 80)
        W.start_revision(u['hala'], p)
        b = p.baselines.get(status='DRAFT')
        rows = [{'mid': str(r.milestone_id or ''), 'milestone': r.milestone_name, 'start': r.start.isoformat(), 'due': r.due.isoformat(),
                 'deliverable': r.deliverable, 'role': r.role, 'user': str(r.user_id), 'source': r.source,
                 'hours': str(90 if (r.milestone_name, r.role) == ('Draft report', 'Medical Writer') else r.hours)} for r in b.lines.all()]
        W.save_baseline(u['hala'], p, rows)
        W.submit_baseline(u['hala'], p, 'The client added two review rounds')

        plan_c = [('Analysis plan', 172, 154, 'Signed analysis plan', [('Biostatistician', 'nour', 24)]),
                  ('Survey analysis', 151, 70, 'Tables and report', [('Biostatistician', 'nour', 60), ('Data Manager', 'omar', 20)])]
        p = self.project('Dermatology survey analysis', 'Orchid Labs (sample)', dep['BS'], plan_c, 9600, award=176)
        self.hours(p, {'Analysis plan': {'nour': 22}, 'Survey analysis': {'nour': 64, 'omar': 18}})
        self.done(p, 'Analysis plan', 155)
        self.done(p, 'Survey analysis', 71)
        W.add_cost(u['dina'], p, 'Survey platform licence', '350', self.d(60))
        W.start_closeout(u['hala'], p)
        W.close_technical(u['omar'], p, {'milestones', 'deliverables', 'documents'}, 'All tables delivered')

        p = self.project('Diabetes outcomes study', 'Horus Biotech (sample)', dep['DM'], plan_a[:2], 32400, until=Stage.AWARD)
        p = self.project('Vaccine safety review', 'Lotus Care (sample)', dep['MW'], plan_b[:2], 0, until=Stage.PLAN_CHECK)
        p = self.project('Hospital data audit', 'Nile Pharma (sample)', dep['DM'], [], 0, until=Stage.TECHNICAL)
        p = self.project('Nutrition cohort', 'Sinai Foods (sample)', dep['BS'], [], 0, until=Stage.INTAKE)
        p = self.project('Oncology chart review', 'Delta Health (sample)', dep['MW'], plan_b[:1], 18700, until=Stage.AWARD)
        W.decide(u['karim'], p, 'no', self.d(5), reason='The sponsor cut its budget')

        plan_d = [('Dashboard delivery', 300, 224, 'Dashboard and handover', [('Data Manager', 'omar', 70), ('Data Entry', 'salma', 40)])]
        p = self.project('Hypertension dashboard', 'Orchid Labs (sample)', dep['DM'], plan_d, 7200, award=305)
        self.hours(p, {'Dashboard delivery': {'omar': 68, 'salma': 41}})
        self.done(p, 'Dashboard delivery', 226)
        W.start_closeout(u['hala'], p)
        W.close_technical(u['omar'], p, {'milestones', 'deliverables', 'documents'})
        W.close_financial(u['dina'], p, {'hours', 'costs', 'reconciled'}, 'Invoiced and paid in full')
        W.close_project(u['yara'], p)
        return pw

    def project(self, name, client, dep, plan, amount, award=None, until=Stage.EXECUTION):
        u = self.u
        p = W.create_project(u['karim'], name, client)
        W.save_intake(u['karim'], p, {'interaction_date': str(timezone.localdate() - dt.timedelta(days=60)), 'client_rep': 'Dr Mona Adel',
                                      'contact_email': 'mona.adel@example.com', 'rfb_requested': 'yes', 'requirements': 'ICH-GCP',
                                      'rfb_due': str(timezone.localdate() - dt.timedelta(days=45)), 'scope': 'As agreed with the sponsor.',
                                      'deliverables': ', '.join(x[3] for x in plan) or 'To be agreed', 'department': dep})
        if until == Stage.INTAKE:
            return p
        W.submit_intake(u['karim'], p)
        if until == Stage.TECHNICAL:
            return p
        team = {who for *_, roles in plan for _, who, _ in roles} | {'dina'}  # Finance on every team
        W.assign_team(u['hala'], p, u['hala'].pk, [u[x].pk for x in team])
        rows = [{'mid': '', 'milestone': m if i == 0 else '', 'start': '', 'due': '', 'weeks': str(max(1, abs(s - e) // 7)) if i == 0 else '',
                 'deliverable': dl if i == 0 else '', 'role': role, 'hours': str(h),
                 'user': '', 'source': ''}
                for m, s, e, dl, roles in plan for i, (role, who, h) in enumerate(roles)]
        W.save_plan(u['hala'], p, rows)
        W.submit_plan(u['hala'], p)
        if until == Stage.PLAN_CHECK:
            return p
        W.accept_plan(u['karim'], p)
        total = sum(h for *_, roles in plan for _, _, h in roles)
        W.save_proposal(u['karim'], p, {'amount': str(amount), 'currency': 'USD'}, [{'role': 'All roles', 'hours': str(total), 'amount': str(amount)}])
        W.send_proposal(u['karim'], p, self.d((award or 6) + 4))
        if until == Stage.AWARD:
            return p
        W.decide(u['karim'], p, 'yes', self.d(award), f'WO-{timezone.localdate().year}-{p.pk:03d}', '')
        p = Project.objects.get(pk=p.pk)
        rows = [{'mid': '', 'milestone': m if i == 0 else '', 'start': self.d(s) if i == 0 else '', 'due': self.d(e) if i == 0 else '',
                 'deliverable': dl if i == 0 else '', 'role': role, 'hours': str(h), 'user': str(u[who].pk), 'source': ''}
                for m, s, e, dl, roles in plan for i, (role, who, h) in enumerate(roles)]
        W.save_baseline(u['hala'], p, rows)
        W.submit_baseline(u['hala'], p, 'Original baseline')
        W.decide_baseline(u['sherif'], p, True)
        return Project.objects.get(pk=p.pk)

    def hours(self, p, spent):
        """Spread the hours over working days after the award, at most 6 a day, ending yesterday at the latest."""
        start = p.decision_date + dt.timedelta(days=1)
        for mname, people in spent.items():
            m = p.milestones.get(name=mname)
            first = max(start, m.start)
            for who, total in people.items():
                user = self.u[who]
                role = m.allocations.filter(user=user).first().role
                cells, day, left = {}, first, total
                while left > 0:
                    if day.weekday() not in (4, 5) and day < timezone.localdate():
                        h = min(6, left)
                        cells[(m.pk, role, day)] = str(h)
                        left -= h
                    day += dt.timedelta(days=1)
                W.save_hours(user, cells, 'Sample work')

    def progress(self, p, name, pct):
        m = p.milestones.get(name=name)
        W.update_milestone(self.u['hala'], p, m.pk, 'IN_PROGRESS', pct)

    def done(self, p, name, days_ago):
        m = p.milestones.get(name=name)
        W.complete_milestone(self.u['hala'], p, m.pk, self.d(days_ago), 'Accepted by the sponsor')
