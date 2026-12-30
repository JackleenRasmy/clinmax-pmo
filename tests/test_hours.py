import datetime as dt
from decimal import Decimal

from core.errors import AccessDenied, RuleError
from execution.metrics import for_project
from execution.models import HourEntry
from projects import workflow as W
from projects.models import Stage

from .helpers import Base


class Hours(Base):
    def setUp(self):
        self.p = self.to_stage(Stage.EXECUTION)
        self.m = self.p.milestones.get(name='Set-up')

    def save(self, user, values, reason=''):
        return W.save_hours(user, values, reason=reason)

    def test_record_and_metrics(self):
        self.save(self.mem, {(self.m.pk, 'Data Entry', self.day(1)): '6', (self.m.pk, 'Data Entry', self.day(2)): '7.5'})
        fig = for_project(self.p)
        ms = next(f for f in fig.milestones if f.m.pk == self.m.pk)
        self.assertEqual(ms.actual, Decimal('13.5'))
        self.assertEqual(ms.planned, Decimal('50'))
        self.assertEqual(ms.variance, Decimal('-36.5'))
        self.assertEqual(ms.variance_pct, -73)
        self.m.refresh_from_db()
        self.assertEqual(self.m.status, 'IN_PROGRESS')

    def test_more_than_24_hours_a_day_refused_across_projects(self):
        self.save(self.tech, {(self.m.pk, 'Data Manager', self.day(1)): '20'})
        other = self.p.milestones.get(name='Analysis')
        with self.assertRaisesRegex(RuleError, 'a day can hold 24'):
            self.save(self.tech, {(other.pk, 'Biostatistician', self.day(1)): '5'})
        with self.assertRaisesRegex(RuleError, 'not a valid number|valid number'):
            self.save(self.tech, {(other.pk, 'Biostatistician', self.day(1)): '30'})

    def test_future_date_refused(self):
        with self.assertRaisesRegex(RuleError, 'future'):
            self.save(self.mem, {(self.m.pk, 'Data Entry', self.day(-1)): '4'})

    def test_not_assigned_refused(self):
        with self.assertRaises(AccessDenied):
            self.save(self.out, {(self.m.pk, 'Data Entry', self.day(1)): '4'})
        with self.assertRaises(AccessDenied):
            self.save(self.mem, {(self.m.pk, 'Data Manager', self.day(1)): '4'})

    def test_changing_saved_hours_needs_reason(self):
        self.save(self.mem, {(self.m.pk, 'Data Entry', self.day(1)): '6'})
        with self.assertRaisesRegex(RuleError, 'reason'):
            self.save(self.mem, {(self.m.pk, 'Data Entry', self.day(1)): '5'})
        with self.assertRaisesRegex(RuleError, 'description'):
            self.save(self.mem, {(self.m.pk, 'Data Entry', self.day(1)): '5'}, reason='Typo')
        W.save_hours(self.mem, {(self.m.pk, 'Data Entry', self.day(1)): '5'}, 'Fix the entry', 'Typo', True)
        e = HourEntry.objects.get()
        self.assertEqual((e.hours, e.change_request, e.description), (Decimal('5'), True, 'Fix the entry'))
        from core.models import Notification
        n = Notification.objects.get(event='hours_change_request')
        for who in ('tm', 'gm', 'pmo', 'bdd'):
            self.assertIn(f'{who}@example.test', n.recipients)
        self.assertNotIn('mem@example.test', n.recipients)
        for text in ('Description: Fix the entry', 'Reason for change: Typo', '6 -> 5 h'):
            self.assertIn(text, n.body)

    def test_change_request_no_ignores_its_texts(self):
        W.save_hours(self.mem, {(self.m.pk, 'Data Entry', self.day(1)): '6'}, 'Text', 'Why', False)
        e = HourEntry.objects.get()
        self.assertEqual((e.change_request, e.description), (False, ''))
        from core.models import Notification
        self.assertFalse(Notification.objects.filter(event='hours_change_request').exists())  # only a change request is e-mailed
        with self.assertRaisesRegex(RuleError, 'Change request: Yes'):
            W.save_hours(self.mem, {(self.m.pk, 'Data Entry', self.day(1)): '4'}, 'Text', 'Why', False)

    def test_completed_milestone_locks_hours(self):
        self.work(self.p, self.m)
        W.complete_milestone(self.tm, self.p, self.m.pk, self.day(0).isoformat())
        with self.assertRaisesRegex(RuleError, 'locked'):
            self.save(self.mem, {(self.m.pk, 'Data Entry', self.day(1)): '4'})

    def test_all_or_nothing(self):
        with self.assertRaises(RuleError):
            self.save(self.mem, {(self.m.pk, 'Data Entry', self.day(1)): '4', (self.m.pk, 'Data Entry', self.day(-2)): '4'})
        self.assertFalse(HourEntry.objects.exists())

    def test_at_risk_and_forecast(self):
        W.sync_deliverables(self.m, ['A', 'B', 'C', 'D', 'E'])  # five deliverables: 20% each
        W.update_milestone(self.tm, self.p, self.m.pk, 'IN_PROGRESS', delivered=[self.m.deliverables.get(name='A').pk])
        self.save(self.tech, {(self.m.pk, 'Data Manager', self.day(d)): '8' for d in (1, 2, 3)})
        f = next(x for x in for_project(self.p).milestones if x.m.pk == self.m.pk)
        self.assertTrue(f.at_risk)  # 48% used at 20% progress
        self.assertEqual(f.forecast, Decimal('120'))

    def test_progress_comes_from_delivered_deliverables(self):
        W.sync_deliverables(self.m, ['Protocol', 'CRF', 'Report', 'Listings'])  # four deliverables: 25% each
        d = {x.name: x.pk for x in self.m.deliverables.all()}
        W.update_milestone(self.tm, self.p, self.m.pk, 'NOT_STARTED', progress='90', delivered=[d['Protocol']])
        self.m.refresh_from_db()
        self.assertEqual((self.m.progress, self.m.status), (25, 'IN_PROGRESS'))  # the typed 90 is ignored; started
        self.client.force_login(self.tm)
        r = self.client.post(f'/projects/{self.p.pk}/do/ms_update/', {'mid': self.m.pk, 'status': 'IN_PROGRESS', 'deliverables': '1',
                                                                    'delivered': [d['Protocol'], d['CRF'], d['Report']]})
        self.m.refresh_from_db()
        self.assertEqual(self.m.progress, 75)
        page = self.client.get(f'/projects/{self.p.pk}/?tab=6').content.decode()
        self.assertIn('Each delivered deliverable adds up to 25%', page)
        for name in ('Protocol', 'CRF', 'Report', 'Listings'):  # one row per deliverable
            self.assertEqual(page.count(f'<span class="tree">↳</span> {name}<'), 1)
        self.assertIn('>25%<', page)  # a delivered deliverable shows its share
        for gone in ('>Actual<', '>Variance<'):
            self.assertNotIn(gone, page)
        W.sync_deliverables(self.m, ['Protocol', 'CRF', 'Report'])  # a revision removes one: 33.33% each
        self.m.refresh_from_db()
        self.assertEqual(self.m.progress, 100)
        self.save(self.tech, {(self.m.pk, 'Data Manager', self.day(1)): '2'})
        W.complete_milestone(self.tm, self.p, self.m.pk, self.day(0).isoformat())
        self.assertFalse(self.m.deliverables.filter(done=False).exists())  # completing delivers everything

class HoursPerDeliverable(Base):
    def test_each_deliverable_has_its_own_line_and_left_hours(self):
        p = self.to_stage(Stage.BASELINE)
        d = lambda n: self.day(n).isoformat()
        rows = [{'mid': '', 'milestone': 'Set-up', 'deliverable': 'Protocol', 'start': d(40), 'due': d(30), 'role': 'Data Manager', 'hours': '30', 'user': str(self.tech.pk)},
                {'mid': '', 'milestone': '', 'deliverable': 'CRF', 'start': d(29), 'due': d(10), 'role': 'Data Manager', 'hours': '10', 'user': str(self.tech.pk)},
                {'mid': '', 'milestone': 'Analysis', 'deliverable': 'Report', 'start': d(9), 'due': d(1), 'role': 'Biostatistician', 'hours': '40', 'user': str(self.tech.pk)}]
        W.save_baseline(self.tm, p, [{'source': '', 'weeks': '', **r} for r in rows])
        W.submit_baseline(self.tm, p)
        W.decide_baseline(self.gm, p, True)
        m = p.milestones.get(name='Set-up', active=True)
        prot, crf = m.deliverables.get(name='Protocol'), m.deliverables.get(name='CRF')
        W.save_hours(self.tech, {(m.pk, prot.pk, 'Data Manager', self.day(1)): '6', (m.pk, crf.pk, 'Data Manager', self.day(1)): '2'})
        self.client.force_login(self.tech)
        page = self.client.get(f'/hours/?week={self.day(1).isoformat()}').content.decode()
        for name in ('Protocol', 'CRF', 'Report'):
            self.assertIn(f'<span class="tree">↳</span> {name}', page)
        self.assertEqual(m.allocations.get().hours, 40)  # one allocation per person and role on the milestone
        page = self.client.get(f'/projects/{p.pk}/?tab=6').content.decode()
        self.assertIn('<td class="r">24</td>', page)  # Protocol: 30 planned, 6 recorded
        self.assertIn('<td class="r">8</td>', page)  # CRF: 10 planned, 2 recorded
        other = p.milestones.get(name='Analysis', active=True).deliverables.get()
        with self.assertRaises(AccessDenied):
            W.save_hours(self.tech, {(m.pk, other.pk, 'Data Manager', self.day(1)): '1'})  # not a deliverable of Set-up
