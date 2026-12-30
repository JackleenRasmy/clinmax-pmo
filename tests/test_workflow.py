from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from core.errors import AccessDenied, RuleError
from core.models import AuditEvent, Notification
from projects import workflow as W
from projects.models import Project, Stage

from .helpers import Base, rows


class Lifecycle(Base):
    def test_full_lifecycle_to_closed(self):
        p = self.to_stage(Stage.EXECUTION)
        self.assertEqual(p.stage, Stage.EXECUTION)
        self.assertTrue(p.code.startswith('CMX-') and p.code.endswith('-DM'))
        ms = list(p.milestones.order_by('order'))
        self.assertEqual([m.name for m in ms], ['Set-up', 'Analysis'])
        with self.assertRaisesRegex(RuleError, 'All milestones must be completed'):
            W.start_closeout(self.tm, p)
        for m in ms:
            self.work(p, m)
            W.complete_milestone(self.tm, p, m.pk, self.day(1).isoformat(), 'Delivered')
        self.assertEqual(Notification.objects.filter(event='milestone_completed').count(), 2)
        W.start_closeout(self.tm, p)
        self.assertEqual(self.refresh(p).stage, Stage.CLOSEOUT)
        self.assertEqual(set(Notification.objects.filter(project=p, event__startswith='closeout').values_list('event', flat=True)),
                         {'closeout_technical', 'closeout_financial'})
        with self.assertRaisesRegex(RuleError, 'Technical closeout'):
            W.close_project(self.pmo, p)
        W.close_technical(self.tech, p, {'milestones', 'deliverables', 'documents'})
        with self.assertRaisesRegex(RuleError, 'Financial closeout'):
            W.close_project(self.pmo, p)
        with self.assertRaisesRegex(RuleError, 'Confirm every point'):
            W.close_financial(self.fin, p, {'hours'}, 'Paid')
        W.close_financial(self.fin, p, {'hours', 'reconciled'}, 'Invoiced and paid')
        W.close_project(self.pmo, p)
        p = self.refresh(p)
        self.assertEqual(p.stage, Stage.CLOSED)
        with self.assertRaises(RuleError):
            W.update_milestone(self.tm, p, ms[0].pk, 'IN_PROGRESS', 50)

    def test_milestone_email_content(self):
        p = self.to_stage(Stage.EXECUTION)
        m = p.milestones.get(name='Set-up')
        self.work(p, m)
        W.complete_milestone(self.tm, p, m.pk, self.day(0).isoformat(), 'Accepted by sponsor')
        n = Notification.objects.get(event='milestone_completed')
        for text in (p.name, 'Set-up', 'Completed on', 'Overall progress', 'Accepted by sponsor'):
            self.assertIn(text, n.body)
        self.assertEqual(n.status, 'HELD')  # e-mail not configured: kept, not lost
        self.assertIn('tm@example.test', n.recipients)


class Rules(Base):
    def test_intake_fields_are_optional(self):
        p = W.create_project(self.bd, 'Empty', 'Client')
        W.submit_intake(self.bd, p)  # every First Interaction field is optional
        self.assertEqual(Project.objects.get(pk=p.pk).stage, Stage.TECHNICAL)

    def test_first_interaction_rules(self):
        p = W.create_project(self.bd, 'RFB', 'Client')
        with self.assertRaisesRegex(RuleError, 'valid e-mail'):
            W.save_intake(self.bd, p, {'contact_email': 'not-an-address'})
        with self.assertRaisesRegex(RuleError, 'future'):
            W.save_intake(self.bd, p, {'interaction_date': str(timezone.localdate() + timedelta(days=3))})
        W.save_intake(self.bd, p, {'interaction_date': '2026-01-05', 'client_rep': 'Dr Zqx', 'contact_phone': '+20 100 123 4567',
                                   'rfb_requested': 'yes'})
        W.save_intake(self.bd, p, {'rfb_requested': 'no'})  # no RFB: the project stays at First Interaction
        with self.assertRaisesRegex(RuleError, 'No RFB'):
            W.submit_intake(self.bd, p)
        self.assertEqual(p.__class__.objects.get(pk=p.pk).stage, Stage.INTAKE)

    def test_wrong_role_cannot_move_project(self):
        p = self.to_stage(Stage.INTAKE)
        for user in (self.tm, self.mem, self.fin):
            with self.assertRaises(AccessDenied):
                W.submit_intake(user, p)

    def test_action_in_wrong_stage_is_refused(self):
        p = self.to_stage(Stage.TECHNICAL)
        with self.assertRaisesRegex(RuleError, 'not possible'):
            W.send_proposal(self.bd, p)
        with self.assertRaises(RuleError):
            W.decide(self.bd, p, 'yes', self.day(0).isoformat(), 'WO-9')

    def test_award_needs_only_decision_and_date(self):
        p = self.to_stage(Stage.AWARD)
        W.decide(self.bd, p, 'yes', self.day(0).isoformat())
        p = self.refresh(p)
        self.assertEqual((p.stage, p.reference), (Stage.BASELINE, ''))
        self.assertIsNone(p.approved_amount)  # the Proposal step no longer asks an amount

    def test_decision_date_cannot_be_future(self):
        p = self.to_stage(Stage.AWARD)
        with self.assertRaisesRegex(RuleError, 'future'):
            W.decide(self.bd, p, 'yes', self.day(-3).isoformat(), 'WO-2')

    def test_not_awarded_keeps_records_and_locks(self):
        p = self.to_stage(Stage.AWARD)
        W.decide(self.bd, p, 'no', self.day(0).isoformat())  # the reason is optional
        p = self.refresh(p)
        self.assertEqual((p.status, p.status_reason), (Project.Status.NOT_AWARDED, ''))
        self.assertNotIn('Reason:', p.notifications.get(event='step_not_awarded').body)
        self.client.force_login(self.bd)
        self.assertContains(self.client.get(f'/projects/{p.pk}/?tab=4'), 'Not awarded')
        self.assertTrue(p.documents.model.objects is not None)
        with self.assertRaises(RuleError):
            W.save_submission(self.bd, p, {'next_follow_up': self.day(-5).isoformat()})

    def test_submitted_plan_goes_straight_to_proposal(self):
        p = self.to_stage(Stage.PROPOSAL)
        self.assertEqual(p.plans.get().status, 'ACCEPTED')  # no Plan Check step
        self.assertTrue(Notification.objects.filter(project=p, event='step_1').exists())
        self.assertFalse(Notification.objects.filter(project=p, event='step_2').exists())

    def test_plan_rows_are_validated(self):
        p = self.to_stage(Stage.TECHNICAL)
        W.assign_team(self.tm, p, self.tm.pk, [self.tech.pk])
        with self.assertRaises(RuleError) as e:
            W.save_plan(self.tech, p, rows(('A', '', 'two', 'Writer', 'abc'), ('A', '', '', '', '5'), ('B', '', 999, 'Writer', 5)))
        text = ' '.join(e.exception.problems)
        self.assertIn('not a valid number', text)
        self.assertIn('not a number of weeks', text)

    def test_plan_milestone_with_several_deliverables(self):
        p = self.to_stage(Stage.TECHNICAL)
        W.assign_team(self.tm, p, self.tm.pk, [self.tech.pk])
        posted = [{'mid': '', 'milestone': 'Set-up', 'weeks': '3', 'deliverable': 'Protocol', 'role': 'Medical Writer', 'hours': '10'},
                  {'mid': '', 'milestone': '', 'weeks': '2', 'deliverable': 'CRF', 'role': 'Data Manager', 'hours': '8'},
                  {'mid': '', 'milestone': '', 'weeks': '', 'deliverable': '', 'role': 'Data Entry', 'hours': '4'}]
        plan = W.save_plan(self.tech, p, [{'start': '', 'due': '', 'user': '', 'source': '', **r} for r in posted])
        lines = list(plan.lines.all())
        self.assertEqual([(r.milestone_name, r.deliverable, r.role) for r in lines],
                         [('Set-up', 'Protocol', 'Medical Writer'), ('Set-up', 'CRF', 'Data Manager'), ('Set-up', 'CRF', 'Data Entry')])
        self.assertEqual([r.weeks for r in lines], [3, 2, 2])  # each deliverable has its timeline; another role shares it
        self.assertEqual(lines[0].timeline, '3 weeks')
        from planning import lines as PL
        self.assertEqual(PL.milestone_weeks(lines), {'Set-up': 5})  # deliverables one after the other
        self.assertEqual(W.checks(p)[1][0], True)
        posted[1]['weeks'] = ''
        W.save_plan(self.tech, p, [{'start': '', 'due': '', 'user': '', 'source': '', **r} for r in posted])
        self.assertIn('Set-up, CRF: the timeline', ' '.join(PL.plan_gaps(list(p.plans.get(status='DRAFT').lines.all()))))
        posted[1]['weeks'] = '2'
        W.save_plan(self.tech, p, [{'start': '', 'due': '', 'user': '', 'source': '', **r} for r in posted])
        self.client.force_login(self.tech)
        page = self.client.get(f'/projects/{p.pk}/?tab=1').content.decode()
        for gone in ('Main risks', 'Assumptions', 'Dependencies', 'Feasible'):
            self.assertNotIn(gone, page)
        self.assertIn('name="r_weeks"', page)
        self.assertIn('data-add-sub', page)  # each milestone has its own "Add deliverable" button
        self.assertEqual(page.count('<tr class="sub">'), 2 + 1)  # two deliverable rows under Set-up, plus the empty row template

    def test_award_turns_plan_weeks_into_baseline_dates(self):
        p = self.to_stage(Stage.BASELINE)  # plan: Set-up 4 weeks, then Analysis 4 weeks
        day = p.decision_date
        first = {r.milestone_name: r for r in reversed(p.baselines.get(status='DRAFT').lines.all())}
        self.assertEqual((first['Set-up'].start, first['Set-up'].due), (day, day + timedelta(days=27)))
        self.assertEqual((first['Analysis'].start, first['Analysis'].due), (day + timedelta(days=28), day + timedelta(days=55)))

    def test_baseline_milestone_with_several_deliverables(self):
        p = self.to_stage(Stage.BASELINE)
        d = lambda n: self.day(n).isoformat()
        posted = [{'mid': '', 'milestone': 'Set-up', 'deliverable': 'Protocol', 'start': d(40), 'due': d(30), 'role': 'Data Manager', 'hours': '30', 'user': str(self.tech.pk)},
                  {'mid': '', 'milestone': '', 'deliverable': 'CRF', 'start': d(29), 'due': d(10), 'role': 'Data Entry', 'hours': '10', 'user': str(self.mem.pk)},
                  {'mid': '', 'milestone': '', 'deliverable': '', 'start': '', 'due': '', 'role': 'Data Manager', 'hours': '10', 'user': str(self.tech.pk)},
                  {'mid': '', 'milestone': 'Analysis', 'deliverable': 'Report', 'start': d(9), 'due': d(1), 'role': 'Biostatistician', 'hours': '40', 'user': str(self.tech.pk)}]
        W.save_baseline(self.tm, p, [{'source': '', 'weeks': '', **r} for r in posted])
        lines = list(p.baselines.get(status='DRAFT').lines.all())
        self.assertEqual([(r.deliverable, r.start, r.due) for r in lines][2], ('CRF', self.day(29), self.day(10)))  # shares CRF's dates
        W.submit_baseline(self.tm, p, 'Two deliverables')
        W.decide_baseline(self.gm, p, True)
        m = p.milestones.get(name='Set-up', active=True)
        self.assertEqual((m.start, m.due, m.deliverable), (self.day(40), self.day(10), 'Protocol; CRF'))  # earliest start, latest due
        self.client.force_login(self.tm)
        page = self.client.get(f'/projects/{p.pk}/?tab=5').content.decode()
        self.assertIn('Protocol', page)
        self.assertIn('CRF', page)

    def test_baseline_cannot_be_approved_by_its_author(self):
        p = self.to_stage(Stage.BASELINE)
        admin = self.admin  # admin may edit and approve
        start, due = self.day(40).isoformat(), self.day(-20).isoformat()
        W.save_baseline(admin, p, rows(('Set-up', start, due, 'Data Manager', 30, self.tech.pk), ('', '', '', 'Data Entry', 20, self.mem.pk),
                                       ('Analysis', due, due, 'Biostatistician', 40, self.tech.pk)))
        W.submit_baseline(admin, p)
        with self.assertRaisesRegex(RuleError, 'another person'):
            W.decide_baseline(admin, p, True)

    def test_baseline_without_proposal_hours_needs_no_explanation(self):
        p = self.to_stage(Stage.BASELINE)  # the Proposal step no longer records hours, so there is nothing to compare
        start, due = self.day(40).isoformat(), self.day(-20).isoformat()
        W.save_baseline(self.tm, p, rows(('Set-up', start, due, 'Data Manager', 50, self.tech.pk)))
        W.submit_baseline(self.tm, p)
        self.assertEqual(p.baselines.get(version=1).status, 'SUBMITTED')

    def test_revision_keeps_history(self):
        p = self.to_stage(Stage.EXECUTION)
        v1 = p.baselines.get(status='APPROVED')
        W.start_revision(self.tm, p)
        b = p.baselines.get(status='DRAFT')
        self.assertEqual(b.version, 2)
        data = [{'mid': str(r.milestone_id or ''), 'milestone': r.milestone_name, 'start': r.start.isoformat(), 'due': r.due.isoformat(),
                 'deliverable': '', 'role': r.role, 'hours': str(r.hours + (20 if r.role == 'Data Entry' else 0)), 'user': str(r.user_id), 'source': ''}
                for r in b.lines.all()]
        W.save_baseline(self.tm, p, data)
        W.submit_baseline(self.tm, p)  # no reason is asked
        W.decide_baseline(self.gm, p, True)
        v1.refresh_from_db()
        self.assertEqual(v1.status, 'SUPERSEDED')
        self.assertEqual(v1.total, Decimal('90'))
        alloc = p.milestones.get(name='Set-up').allocations.get(role='Data Entry')
        self.assertEqual(alloc.hours, Decimal('40'))

    def test_revision_cannot_rewrite_completed_milestone(self):
        p = self.to_stage(Stage.EXECUTION)
        m = p.milestones.get(name='Set-up')
        self.work(p, m)
        W.complete_milestone(self.tm, p, m.pk, self.day(0).isoformat())
        W.start_revision(self.tm, p)
        b = p.baselines.get(status='DRAFT')
        data = [{'mid': str(r.milestone_id or ''), 'milestone': r.milestone_name, 'start': r.start.isoformat(), 'due': r.due.isoformat(),
                 'deliverable': '', 'role': r.role, 'hours': '99', 'user': str(r.user_id), 'source': ''} for r in b.lines.all()]
        W.save_baseline(self.tm, p, data)
        with self.assertRaisesRegex(RuleError, 'completed'):
            W.submit_baseline(self.tm, p, 'More hours')

    def test_new_milestone_needs_earlier_ones_completed_and_reported_to_finance(self):
        p = self.to_stage(Stage.EXECUTION)
        first, second = p.milestones.get(name='Set-up'), p.milestones.get(name='Analysis')
        self.work(p, first)
        W.complete_milestone(self.tm, p, first.pk, self.day(0).isoformat())
        W.start_revision(self.tm, p)
        b = p.baselines.get(status='DRAFT')
        data = [{'mid': str(r.milestone_id or ''), 'milestone': r.milestone_name, 'start': r.start.isoformat(), 'due': r.due.isoformat(),
                 'deliverable': r.deliverable, 'role': r.role, 'hours': str(r.hours), 'user': str(r.user_id), 'source': ''}
                for r in b.lines.all()]
        last = max(r.due for r in b.lines.all())
        data.append({'mid': '', 'milestone': 'Report', 'start': last.isoformat(), 'due': (last + timedelta(days=20)).isoformat(),
                     'deliverable': 'Final report', 'role': 'Data Manager', 'hours': '10', 'user': str(self.tech.pk), 'source': ''})
        W.save_baseline(self.tm, p, data)
        with self.assertRaisesRegex(RuleError, 'only after "Analysis" is completed'):
            W.submit_baseline(self.tm, p)
        W.save_hours(self.tech, {(second.pk, 'Biostatistician', self.day(1)): '2'})
        W.complete_milestone(self.tm, p, second.pk, self.day(0).isoformat())
        Notification.objects.filter(event='milestone_completed', milestone=first).update(status='SENT')
        with self.assertRaisesRegex(RuleError, '"Analysis" is reported to Finance'):  # its e-mail was not sent (held)
            W.submit_baseline(self.tm, p)
        Notification.objects.filter(event='milestone_completed', milestone=second).delete()
        W.report_to_finance(self.tm, p, second.pk)
        n = Notification.objects.get(event='milestone_completed', milestone=second)
        self.assertEqual(n.recipients, [self.fin.email.lower()])
        n.status = 'SENT'
        n.save()
        with self.assertRaisesRegex(RuleError, 'already reported'):
            W.report_to_finance(self.tm, p, second.pk)
        W.submit_baseline(self.tm, p)  # the completed milestones' hours are unchanged, so it goes through
        W.decide_baseline(self.gm, p, True)
        self.assertTrue(p.milestones.filter(name='Report', active=True).exists())

    def test_add_milestone_holds_only_the_new_one(self):
        p = self.to_stage(Stage.EXECUTION)
        with self.assertRaisesRegex(RuleError, 'only after "Set-up" is completed'):
            W.start_addition(self.tm, p)
        for m in p.milestones.filter(active=True):
            self.work(p, m)
            W.complete_milestone(self.tm, p, m.pk, self.day(0).isoformat())
        Notification.objects.filter(event='milestone_completed').update(status='SENT')  # reached Finance (on the team)
        b = W.start_addition(self.tm, p)
        self.assertEqual(b.lines.count(), 0)  # nothing copied from the earlier milestones
        W.save_baseline(self.tm, p, [
            {'mid': '', 'milestone': 'Set-up', 'start': self.day(0).isoformat(), 'due': self.day(-5).isoformat(),
             'deliverable': 'X', 'role': 'Data Manager', 'hours': '3', 'user': str(self.tech.pk), 'source': ''}])
        with self.assertRaisesRegex(RuleError, '"Set-up" already exists'):
            W.submit_baseline(self.tm, p)
        W.save_baseline(self.tm, p, [
            {'mid': '', 'milestone': 'Report', 'start': self.day(0).isoformat(), 'due': self.day(-10).isoformat(),
             'deliverable': 'Final report', 'role': 'Data Manager', 'hours': '5', 'user': str(self.tech.pk), 'source': ''}])
        W.submit_baseline(self.tm, p)
        mail = Notification.objects.filter(event='baseline_submitted').first()
        self.assertIn('Hours of the new milestone: 5', mail.body)
        before = p.baselines.get(status='APPROVED')
        W.decide_baseline(self.gm, p, True)
        self.assertEqual(p.baselines.get(status='APPROVED').pk, before.pk)  # the same baseline in force, now with the new milestone
        self.assertEqual(p.baselines.get(pk=b.pk).status, 'ADDED')
        new = p.milestones.get(name='Report', active=True)
        self.assertEqual(sum(a.hours for a in new.allocations.all()), 5)  # only its own hours
        self.assertEqual(p.milestones.get(name='Set-up').status, 'COMPLETED')
        W.save_hours(self.tech, {(new.pk, new.deliverables.get().pk, 'Data Manager', self.day(0)): '2'})  # open: the earlier ones are done

    def test_change_request_text(self):
        p = self.to_stage(Stage.EXECUTION)
        self.client.force_login(self.tm)
        self.assertContains(self.client.get(f'/projects/{p.pk}/?tab=6'), 'Change Request')
        r = self.client.post(f'/projects/{p.pk}/do/change_request/', {'change_request': ' Add 2 extra sites '}, follow=True)
        self.assertContains(r, 'Change Request saved.')
        self.assertEqual(self.refresh(p).change_request, 'Add 2 extra sites')
        self.assertTrue(AuditEvent.objects.filter(action='change_request_saved', project=p).exists())
        with self.assertRaises(AccessDenied):
            W.save_change_request(self.mem, p, 'x')

    def test_project_technical_manager_approves_the_baseline(self):
        from .helpers import person
        p = self.to_stage(Stage.BASELINE)
        b = p.baselines.get(status='DRAFT')
        data = [{'mid': '', 'milestone': r.milestone_name, 'start': r.start.isoformat(), 'due': r.due.isoformat(), 'deliverable': r.deliverable,
                 'role': r.role, 'hours': str(r.hours), 'user': str(self.tech.pk), 'source': ''} for r in b.lines.all()]
        W.save_baseline(self.pmo, p, data)  # PMO prepares
        W.submit_baseline(self.pmo, p)
        mail = Notification.objects.filter(project=p, event='baseline_submitted').first()
        self.assertIn(self.tm.email.lower(), mail.recipients)  # the request goes to the project's technical manager
        other = person('tm2', 'technical_manager', title='Technical Manager')
        W.assign_team(self.tm, p, self.tm.pk, [self.tech.pk, self.mem.pk, self.fin.pk, other.pk])
        with self.assertRaisesRegex(AccessDenied, "project's technical manager"):
            W.decide_baseline(other, p, True)  # a technical manager, but not this project's
        W.decide_baseline(self.tm, p, True)
        self.assertEqual(self.refresh(p).stage, Stage.EXECUTION)

    def test_reopen_needs_reason_and_recomplete_sends_new_email(self):
        p = self.to_stage(Stage.EXECUTION)
        m = p.milestones.get(name='Set-up')
        self.work(p, m)
        W.complete_milestone(self.tm, p, m.pk, self.day(0).isoformat())
        with self.assertRaisesRegex(RuleError, 'why'):
            W.reopen_milestone(self.tm, p, m.pk, '')
        W.reopen_milestone(self.tm, p, m.pk, 'Client found errors')
        self.work(p, m)
        W.complete_milestone(self.tm, p, m.pk, self.day(0).isoformat())
        self.assertEqual(Notification.objects.filter(event='milestone_completed', milestone=m).count(), 2)

    def test_on_hold_blocks_changes(self):
        p = self.to_stage(Stage.EXECUTION)
        W.set_status(self.pmo, p, 'ON_HOLD', 'Sponsor paused')
        with self.assertRaisesRegex(RuleError, 'on hold'):
            W.update_milestone(self.tm, p, p.milestones.first().pk, 'IN_PROGRESS', 10)
        W.set_status(self.pmo, p, 'ACTIVE', 'Resumed')
        W.update_milestone(self.tm, p, p.milestones.first().pk, 'IN_PROGRESS', 10)

    def test_every_change_is_audited_and_audit_is_append_only(self):
        p = self.to_stage(Stage.EXECUTION)
        actions = set(AuditEvent.objects.filter(project=p).values_list('action', flat=True))
        for a in ('project_created', 'intake_saved', 'stage_changed', 'plan_saved', 'awarded', 'baseline_approved'):
            self.assertIn(a, actions)
        e = AuditEvent.objects.first()
        with self.assertRaises(TypeError):
            e.save()
        with self.assertRaises(TypeError):
            AuditEvent.objects.all().delete()
        with self.assertRaises(TypeError):
            AuditEvent.objects.update(summary='x')


class HoursBeforeCompletion(Base):
    def test_milestones_run_in_order(self):
        p = self.to_stage(Stage.EXECUTION)
        first, second = p.milestones.get(name='Set-up'), p.milestones.get(name='Analysis')
        with self.assertRaisesRegex(RuleError, 'cannot start until "Set-up" is completed'):
            W.save_hours(self.tech, {(second.pk, 'Biostatistician', self.day(1)): '2'})
        with self.assertRaisesRegex(RuleError, 'cannot start until "Set-up" is completed'):
            W.update_milestone(self.tm, p, second.pk, 'IN_PROGRESS')
        self.client.force_login(self.tech)
        self.assertContains(self.client.get('/hours/'), 'Starts after Set-up is completed')
        self.work(p, first)
        W.complete_milestone(self.tm, p, first.pk, self.day(0).isoformat())
        W.save_hours(self.tech, {(second.pk, 'Biostatistician', self.day(1)): '2'})  # open now
        second.refresh_from_db()
        self.assertEqual(second.status, 'IN_PROGRESS')

    def test_delivered_deliverable_counts_by_hours(self):
        p = self.to_stage(Stage.EXECUTION)
        m = p.milestones.get(name='Set-up')  # one deliverable, 50 h planned
        d = m.deliverables.get()
        W.save_hours(self.mem, {(m.pk, d.pk, 'Data Entry', self.day(1)): '10'})
        W.update_milestone(self.tm, p, m.pk, 'IN_PROGRESS', delivered=[d.pk])
        m.refresh_from_db()
        self.assertEqual(m.progress, 20)  # delivered, but 10 of 50 h spent
        W.update_milestone(self.tm, p, m.pk, 'IN_PROGRESS', delivered=[])
        m.refresh_from_db()
        self.assertEqual(m.progress, 0)

    def test_milestone_needs_recorded_hours_before_completion(self):
        p = self.to_stage(Stage.EXECUTION)
        m = p.milestones.get(name='Set-up')
        with self.assertRaisesRegex(RuleError, 'No working hours are recorded'):
            W.complete_milestone(self.tm, p, m.pk, self.day(0).isoformat())
        self.client.force_login(self.tm)
        page = self.client.get(f'/projects/{p.pk}/milestones/{m.pk}/complete/')
        self.assertContains(page, 'No working hours are recorded on this milestone yet')
        self.assertNotContains(page, 'Complete and send')
        r = self.client.post(f'/projects/{p.pk}/milestones/{m.pk}/complete/', {'date': self.day(0).isoformat()}, follow=True)
        self.assertContains(r, 'No working hours are recorded')
        m.refresh_from_db()
        self.assertFalse(m.done)
        W.save_hours(self.mem, {(m.pk, 'Data Entry', self.day(1)): '3'})
        W.complete_milestone(self.tm, p, m.pk, self.day(0).isoformat())
        m.refresh_from_db()
        self.assertTrue(m.done)


class Approvals(Base):
    def test_deputy_gm_approves_or_returns_the_plan(self):
        from core.models import Notification
        p = self.to_stage(Stage.TECHNICAL)
        W.assign_team(self.tm, p, self.tm.pk, [self.tech.pk])
        W.save_plan(self.tech, p, rows(('Set-up', '', 4, 'Data Manager', 30)))
        W.submit_plan(self.tech, p)
        p = self.refresh(p)
        self.assertEqual(p.stage, Stage.TECHNICAL)  # waits for the Deputy GM
        self.assertIn('gm@example.test', Notification.objects.get(project=p, event='plan_submitted').recipients)
        with self.assertRaisesRegex(RuleError, 'waiting'):
            W.save_plan(self.tech, p, rows(('Set-up', '', 4, 'Data Manager', 20)))
        with self.assertRaises(AccessDenied):
            W.decide_plan(self.tm, p, True)  # only the Deputy GM (or Admin)
        with self.assertRaisesRegex(RuleError, 'why'):
            W.decide_plan(self.gm, p, False)
        W.decide_plan(self.gm, p, False, 'Add the closeout milestone')
        plan = p.plans.get()
        self.assertEqual((plan.status, plan.return_reason), ('DRAFT', 'Add the closeout milestone'))
        W.save_plan(self.tech, p, rows(('Set-up', '', 4, 'Data Manager', 30), ('Closeout', '', 1, 'Data Manager', 5)))
        W.submit_plan(self.tech, p)
        W.decide_plan(self.gm, p, True)
        self.assertEqual(self.refresh(p).stage, Stage.PROPOSAL)

    def test_bd_director_approves_the_proposal_before_the_client(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from documents import storage
        from tests.files import pdf_bytes
        p = self.to_stage(Stage.PROPOSAL)
        with self.assertRaisesRegex(RuleError, 'Upload the Proposal'):
            W.ask_proposal_approval(self.bd, p)
        storage.store(self.bd, p, 'PROPOSAL', SimpleUploadedFile('p.pdf', pdf_bytes()))
        W.ask_proposal_approval(self.bd, p)
        with self.assertRaises(AccessDenied):
            W.decide_proposal(self.bd, p, True)  # Business Development cannot approve its own proposal
        W.decide_proposal(self.bdd, p, False, 'Check the price')
        self.assertEqual(self.refresh(p).proposal_review, 'RETURNED')
        with self.assertRaisesRegex(RuleError, 'BD Director must approve'):
            W.save_submission(self.bd, p, {'submitted': 'yes', 'submitted_on': self.day(1).isoformat()})
        W.ask_proposal_approval(self.bd, p)
        W.decide_proposal(self.bdd, p, True)
        storage.store(self.bd, self.refresh(p), 'PROPOSAL', SimpleUploadedFile('p2.pdf', pdf_bytes()))
        self.assertEqual(self.refresh(p).proposal_review, '')  # a new file needs a new approval
        W.ask_proposal_approval(self.bd, p)
        W.decide_proposal(self.bdd, p, True)
        W.save_submission(self.bd, p, {'submitted': 'yes', 'submitted_on': self.day(1).isoformat()})
        W.send_proposal(self.bd, p)
        self.assertEqual(self.refresh(p).stage, Stage.AWARD)
