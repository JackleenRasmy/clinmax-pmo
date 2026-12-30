"""Temporary passwords are e-mailed and never stored; every completed route step e-mails the Deputy GM and the Technical Manager."""
from django.core import mail
from django.test import override_settings

from core.models import Notification
from projects import workflow as W
from projects.models import Stage

from .helpers import FIRST, Base

SEND = dict(EMAIL_CONFIGURED=True, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')


class AccountEmail(Base):
    @override_settings(**SEND)
    def test_new_user_gets_password_by_email_and_it_is_not_stored(self):
        self.client.force_login(self.admin)
        r = self.client.post('/admin/users/new/', {'username': 'newbie', 'full_name': 'New Person', 'email': 'newbie@example.test',
                                                   'roles': [self.mem.roles.first().pk]})
        self.assertContains(r, 'was sent to <b>newbie@example.test</b>')
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        pw = r.context['pw']
        self.assertEqual(msg.to, ['newbie@example.test'])
        self.assertIn(pw, msg.body)
        self.assertIn('Username: newbie', msg.body)
        self.assertIn('/login/', msg.body)
        n = Notification.objects.get(event='account_created')
        self.assertNotIn(pw, n.body)  # never stored
        self.assertIn('(not stored)', n.body)
        self.assertFalse(n.resendable)

    def test_email_required_for_new_user_and_held_without_mail_server(self):
        self.client.force_login(self.admin)
        r = self.client.post('/admin/users/new/', {'username': 'noemail', 'full_name': 'No Email', 'roles': [self.mem.roles.first().pk]})
        self.assertContains(r, 'needed, so the temporary password can be sent')
        r = self.client.post('/admin/users/new/', {'username': 'held', 'full_name': 'Held Person', 'email': 'held@example.test',
                                                   'roles': [self.mem.roles.first().pk]})
        self.assertContains(r, 'E-mail is not configured yet')
        self.assertEqual(Notification.objects.get(event='account_created').status, 'HELD')

    @override_settings(**SEND)
    def test_password_reset_is_emailed(self):
        self.client.force_login(self.admin)
        r = self.client.post(f'/admin/users/{self.mem.pk}/reset/')
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(r.context['pw'], mail.outbox[0].body)
        self.assertIn('was reset', mail.outbox[0].body)


class StepEmail(Base):
    def step_mails(self, p):
        return list(Notification.objects.filter(project=p, event__startswith='step_').order_by('id'))

    def test_every_completed_step_emails_deputy_gm_and_technical_manager_once(self):
        p = self.to_stage(Stage.EXECUTION)
        steps = self.step_mails(p)
        self.assertEqual([s.subject.split(':')[1].split('(')[0].strip() for s in steps],
                         ['Intake', 'Technical Review', 'Proposal', 'Award', 'Baseline'])
        for s in steps:
            self.assertIn('gm@example.test', s.recipients)
            self.assertIn('tm@example.test', s.recipients)
        award = steps[3]
        self.assertEqual(award.event, 'step_4')
        self.assertIn('Next step: Baseline', award.body)
        self.assertIn('Please prepare the baseline within 10 calendar days.', award.body)  # the award details are in the step e-mail
        self.assertIn('fin@example.test', award.recipients)  # Finance is ticked on the Award row
        others = set(Notification.objects.filter(project=p).exclude(event__startswith='step_').values_list('event', flat=True))
        # one e-mail per step; only the approval requests and decisions are separate
        self.assertEqual(others, {'plan_submitted', 'proposal_review', 'proposal_approved', 'baseline_submitted'})

    def test_not_awarded_is_a_completed_step(self):
        p = self.to_stage(Stage.AWARD)
        W.decide(self.bd, p, 'no', self.day(0).isoformat())
        last = self.step_mails(p)[-1]
        self.assertIn('Award (not awarded)', last.body)
        self.assertIn('gm@example.test', last.recipients)

    def test_step_email_can_be_switched_off(self):
        from core.notify import rule_for
        rule = rule_for('step_0')
        rule.enabled = False
        rule.save()
        p = self.to_stage(Stage.TECHNICAL)
        self.assertEqual(self.step_mails(p), [])

    def test_each_step_goes_to_the_roles_ticked_on_its_row(self):
        from accounts.models import Role
        from core.notify import rule_for
        rule = rule_for('step_1')  # Technical Review completed
        rule.roles.set(Role.objects.filter(code__in=['finance', 'pmo']))
        p = self.to_stage(Stage.PROPOSAL)
        technical = self.step_mails(p)[-1]
        self.assertEqual(technical.event, 'step_1')
        self.assertEqual(sorted(technical.recipients), ['fin@example.test', 'pmo@example.test'])
        intake = self.step_mails(p)[0]
        self.assertIn('gm@example.test', intake.recipients)  # other steps keep their own roles


@override_settings(EMAIL_SEND_IN_BACKGROUND=False, **SEND)
class ImmediateSending(Base):
    def test_step_email_is_sent_right_after_the_step_is_saved(self):
        p = self.to_stage(Stage.INTAKE)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            W.submit_intake(self.bd, p)
        step = Notification.objects.get(project=p, event='step_0')
        self.assertEqual(step.status, 'SENT')
        subjects = [m.subject for m in mail.outbox]
        self.assertIn('Step completed: Intake (Asthma registry)', subjects)
        self.assertIn('gm@example.test', next(m for m in mail.outbox if m.subject.startswith('Step completed')).to)

    def test_failed_sending_stays_in_outbox_for_retry(self):
        p = self.to_stage(Stage.INTAKE)
        with override_settings(EMAIL_BACKEND='tests.test_emails.BrokenBackend'):
            with self.captureOnCommitCallbacks(execute=True):
                W.submit_intake(self.bd, p)
        step = Notification.objects.get(project=p, event='step_0')
        self.assertEqual((step.status, step.attempts), ('PENDING', 1))  # kept and retried later
        self.assertIn('Refused', step.last_error)


class BrokenBackend:
    def __init__(self, *a, **kw):
        pass

    def send_messages(self, messages):
        raise ConnectionRefusedError('Refused')


class AssignedPeople(Base):
    def test_assigned_technical_manager_gets_emails_whatever_their_role(self):
        p = self.to_stage(Stage.TECHNICAL)
        W.assign_team(self.tm, p, self.tech.pk, [])  # the technical manager of this project has the Technical Team role
        W.save_plan(self.tech, p, [{'mid': '', 'milestone': 'Set-up', 'start': '', 'due': '', 'weeks': '3',
                                    'deliverable': '', 'role': 'Data Manager', 'hours': '10', 'user': '', 'source': ''}])
        W.submit_plan(self.tech, p)
        W.decide_plan(self.gm, p, True)
        step = Notification.objects.filter(project=p, event__startswith='step_').latest('id')
        self.assertIn('tech@example.test', step.recipients)  # the assigned person
        self.assertNotIn('tm@example.test', step.recipients)  # not every Technical Manager
        self.assertIn('gm@example.test', step.recipients)

    def test_without_assigned_person_everyone_with_the_role_is_told(self):
        p = W.create_project(self.admin, 'Owned by admin', 'Client')  # the admin has no Business Development role and no e-mail here
        self.admin.email = ''
        self.admin.save()
        W.save_intake(self.admin, p, {**FIRST, 'scope': 'y', 'department': self.dm})
        W.submit_intake(self.admin, p)
        step = Notification.objects.get(project=p, event='step_0')
        self.assertIn('tm@example.test', step.recipients)  # no technical manager assigned yet: all Technical Managers

    def test_role_with_nobody_on_the_project_goes_to_everyone_with_the_role(self):
        from core.notify import recipients, rule_for
        p = self.to_stage(Stage.INTAKE)  # Finance is not on this project's team yet
        self.assertIn(self.fin.email.lower(), recipients(rule_for('step_7'), p))
