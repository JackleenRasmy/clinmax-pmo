"""Every page for every role: it opens, shows no money or names it should not, and refuses what the role may not do."""
import re

from django.core.files.uploadedfile import SimpleUploadedFile

from core.errors import RuleError

from execution.models import HourEntry
from projects import workflow as W
from projects.models import Project, Stage

from .helpers import FIRST, Base, rows
from .files import docx_bytes, pdf_bytes, xlsx_bytes

PAGES = ['/', '/dashboard/', '/hours/', '/reports/', '/notifications/', '/audit/', '/admin/users/', '/admin/settings/',
         '/search/?q=asthma', '/admin/users/new/']


class Pages(Base):
    def setUp(self):
        self.p = self.to_stage(Stage.EXECUTION)
        m = self.p.milestones.get(name='Set-up')
        W.save_hours(self.mem, {(m.pk, 'Data Entry', self.day(1)): '6'})
        self.q = W.create_project(self.bd, 'Diabetes study', 'Horus')

    def login(self, u):
        self.client.force_login(u)

    def test_every_page_every_role(self):
        users = [self.admin, self.bd, self.tm, self.tech, self.fin, self.pmo, self.gm, self.mem]
        tabs = [f'/projects/{self.p.pk}/?tab={t}' for t in list(range(9)) + ['files', 'hist']]
        for u in users:
            self.login(u)
            money = u.has('finance.view')
            for url in PAGES + tabs + [f'/projects/{self.q.pk}/']:
                r = self.client.get(url)
                self.assertIn(r.status_code, (200, 403, 404), (u.username, url))
                if r.status_code != 200:
                    continue
                html = r.content.decode()
                self.assertNotIn('Traceback', html)
                if not money:
                    self.assertIsNone(re.search(r'\$\d', html), (u.username, url))
                if not u.has('names.view'):
                    for other in (self.tech, self.mem):
                        if other.pk != u.pk:
                            self.assertNotIn(other.full_name, html, (u.username, url, other.full_name))

    def test_access_rules_on_pages(self):
        self.login(self.mem)
        self.assertEqual(self.client.get('/admin/users/').status_code, 403)
        self.assertEqual(self.client.get('/audit/').status_code, 403)
        self.assertEqual(self.client.get(f'/projects/{self.q.pk}/').status_code, 404)  # not on that team
        self.login(self.tech)
        self.assertEqual(self.client.get(f'/projects/{self.q.pk}/').status_code, 404)  # intake not submitted
        self.login(self.fin)
        self.assertEqual(self.client.get(f'/projects/{self.q.pk}/').status_code, 404)

    def test_post_actions_are_checked_on_the_server(self):
        self.login(self.mem)
        r = self.client.post(f'/projects/{self.p.pk}/do/closeout_start/', follow=True)
        self.assertContains(r, 'does not allow')
        self.assertEqual(self.refresh(self.p).stage, Stage.EXECUTION)
        self.login(self.tm)
        r = self.client.post(f'/projects/{self.p.pk}/do/closeout_start/', follow=True)
        self.assertContains(r, 'All milestones must be completed')

    def test_login_lockout_and_temporary_password(self):
        self.client.logout()
        for _ in range(5):
            self.client.post('/login/', {'username': 'bd', 'password': 'wrong'})
        r = self.client.post('/login/', {'username': 'bd', 'password': 'Passw0rd123'})
        self.assertContains(r, 'Too many wrong passwords')
        self.mem.must_change = True
        self.mem.save()
        self.client.post('/login/', {'username': 'mem', 'password': 'Passw0rd123'})
        self.assertRedirects(self.client.get('/'), '/password/')
        self.assertNotContains(self.client.get('/password/'), 'name="old"')  # no current password to type
        other = self.client_class()  # the temporary password works once only
        r = other.post('/login/', {'username': 'mem', 'password': 'Passw0rd123'})
        self.assertContains(r, 'Wrong username or password')
        r = self.client.post('/password/', {'new': 'MyOwnPass2027', 'again': 'MyOwnPass2027'}, follow=True)
        self.assertContains(r, 'Your password is changed')
        self.mem.refresh_from_db()
        self.assertFalse(self.mem.must_change)
        self.assertTrue(other.login(username='mem', password='MyOwnPass2027'))

    def test_anonymous_redirected(self):
        self.client.logout()
        self.assertEqual(self.client.get('/').status_code, 302)
        self.assertEqual(self.client.get(f'/projects/{self.p.pk}/').status_code, 302)

    def test_hours_page_saves_and_rejects(self):
        self.login(self.mem)
        m = self.p.milestones.get(name='Set-up')
        d = m.deliverables.get(name='Set-up output')
        page = self.client.get(f'/hours/?week={self.day(2).isoformat()}').content.decode()
        self.assertIn('<span class="tree">↳</span> Set-up output', page)  # one line per deliverable under the milestone
        key = f'h|{m.pk}|{d.pk}|{self.day(2).isoformat()}|Data Entry'
        self.assertIn(f'name="{key}"', page)
        r = self.client.post('/hours/', {key: '25', 'week': self.day(2).isoformat()}, follow=True)
        self.assertContains(r, 'not a valid number')
        r = self.client.post('/hours/', {key: '4', 'week': self.day(2).isoformat()}, follow=True)
        self.assertContains(r, 'Saved')
        self.assertEqual(HourEntry.objects.filter(user=self.mem).count(), 2)
        self.assertEqual(HourEntry.objects.get(user=self.mem, date=self.day(2)).deliverable, d)  # saved on the deliverable
        self.assertIn('data-when="change_request=yes" hidden', page)  # Description and Reason show only for Yes
        r = self.client.post('/hours/', {key: '3', 'week': self.day(2).isoformat(), 'change_request': 'yes',
                                         'description': 'Re-entry', 'reason': 'Typo'}, follow=True)
        self.assertContains(r, 'Saved')
        self.assertTrue(HourEntry.objects.get(user=self.mem, date=self.day(2)).change_request)

    def test_intake_file_is_only_attached_and_new_project_flow(self):
        self.login(self.bd)
        self.assertNotContains(self.client.get('/'), 'Intake document')  # the navigator form asks for name and client only
        r = self.client.post('/projects/new/', {'name': 'Nutrition cohort', 'client': 'Sinai Foods'})
        q = Project.objects.get(name='Nutrition cohort')
        self.assertEqual(r['Location'], f'/projects/{q.pk}/?tab=0')  # no review page
        self.client.post(f'/projects/{q.pk}/do/intake_save/', {'file': SimpleUploadedFile('brief.docx', docx_bytes())})  # attached on the tab
        v = q.documents.get(kind='INTAKE').versions.get()
        self.assertIsNone(v.extracted)
        self.assertEqual((q.objective, q.scope), ('', ''))  # nothing taken from the file
        page = self.client.get(f'/projects/{q.pk}/?tab=0')
        self.assertContains(page, 'brief.docx')
        self.assertNotContains(page, '/forms/')
        self.assertNotContains(page, 'Uploaded values confirmed')
        r = self.client.post('/projects/new/', {'name': '', 'client': 'X'}, follow=True)
        self.assertContains(r, 'Write the project name')
        r = self.client.post(f'/projects/{q.pk}/upload/', {'kind': 'INTAKE', 'file': SimpleUploadedFile('brief2.pdf', pdf_bytes())})
        self.assertEqual(r['Location'], f'/projects/{q.pk}/?tab=0')
        self.assertEqual(q.documents.get(kind='INTAKE').versions.count(), 2)

    def test_report_export(self):
        self.login(self.pmo)
        r = self.client.get('/reports/?export=xlsx&by=role')
        self.assertEqual(r['Content-Type'], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        r = self.client.get('/audit/?export=xlsx')
        self.assertEqual(r.status_code, 200)

    def test_csp_header_and_no_inline_script(self):
        self.login(self.admin)
        r = self.client.get('/')
        self.assertIn("default-src 'self'", r['Content-Security-Policy'])
        self.assertNotRegex(r.content.decode(), r'<script>(?!</script>)')


class PlanAttachment(Base):
    def test_plan_file_is_only_attached_and_milestones_are_typed(self):
        p = self.to_stage(Stage.TECHNICAL)
        W.assign_team(self.tm, p, self.tm.pk, [self.tech.pk])
        self.client.force_login(self.tech)
        r = self.client.post(f'/projects/{p.pk}/upload/', {'kind': 'PLAN', 'file': SimpleUploadedFile('plan.xlsx', xlsx_bytes())})
        self.assertEqual(r['Location'], f'/projects/{p.pk}/?tab=1')  # no review page
        v = p.documents.get(kind='PLAN').versions.get()
        self.assertIsNone(v.extracted)  # nothing read from the file
        self.assertFalse(p.plans.exists())  # no milestones taken from it
        page = self.client.get(f'/projects/{p.pk}/?tab=1')
        self.assertContains(page, 'plan.xlsx')
        self.assertNotContains(page, 'Attach the plan file for the record')
        self.assertNotContains(page, 'Uploaded values confirmed')
        W.save_plan(self.tech, p, rows(('Set-up', '', 6, 'Data Manager', 30)))
        W.submit_plan(self.tech, p)
        W.decide_plan(self.gm, p, True)
        self.assertEqual(p.plans.get(status='ACCEPTED').document_id, v.pk)  # the plan keeps a link to the attached file
        self.assertEqual(self.client.get(f'/projects/{p.pk}/files/{v.pk}/').status_code, 200)


class ProposalAttachment(Base):
    def test_proposal_file_is_only_attached_and_kept_from_non_money_roles(self):
        p = self.to_stage(Stage.PROPOSAL)
        self.client.force_login(self.bd)
        r = self.client.post(f'/projects/{p.pk}/upload/', {'kind': 'PROPOSAL', 'file': SimpleUploadedFile('offer.pdf', pdf_bytes())})
        self.assertEqual(r['Location'], f'/projects/{p.pk}/?tab=3')  # no review page
        v = p.documents.get(kind='PROPOSAL').versions.get()
        self.assertIsNone(v.extracted)
        self.assertFalse(p.proposals.exists())  # nothing taken from the file
        page = self.client.get(f'/projects/{p.pk}/?tab=3')
        self.assertContains(page, 'offer.pdf')
        self.assertNotContains(page, 'Total amount')
        self.client.force_login(self.tm)  # no money access
        self.assertNotContains(self.client.get(f'/projects/{p.pk}/?tab=3'), 'offer.pdf')
        self.assertEqual(self.client.get(f'/projects/{p.pk}/files/{v.pk}/').status_code, 404)
        r = self.client.post(f'/projects/{p.pk}/upload/', {'kind': 'PROPOSAL', 'file': SimpleUploadedFile('x.pdf', pdf_bytes())})
        self.assertEqual(r.status_code, 404)


class AwardAttachment(Base):
    def test_signed_order_is_only_attached(self):
        p = self.to_stage(Stage.AWARD)
        self.client.force_login(self.bd)
        r = self.client.post(f'/projects/{p.pk}/upload/', {'kind': 'AWARD', 'file': SimpleUploadedFile('signed_wo.pdf', pdf_bytes())})
        self.assertEqual(r['Location'], f'/projects/{p.pk}/?tab=4')  # no review page
        v = p.documents.get(kind='AWARD').versions.get()
        self.assertIsNone(v.extracted)
        self.assertEqual(self.refresh(p).stage, Stage.AWARD)  # nothing decided from the file
        page = self.client.get(f'/projects/{p.pk}/?tab=4')
        self.assertContains(page, 'signed_wo.pdf')
        self.assertContains(page, '<h2>Work order initiation (only if awarded)</h2>')
        self.assertNotContains(page, 'Signed Work Order or Purchase Order document')
        self.assertContains(page, 'Award date')
        self.assertNotContains(page, 'Signed WO or PO reference')
        self.assertNotContains(page, 'Approved amount')
        self.assertNotContains(page, 'so the reference can be checked later')
        W.decide(self.bd, p, 'yes', self.day(1).isoformat(), 'WO-77')
        self.assertContains(self.client.get(f'/projects/{p.pk}/?tab=4'), 'signed_wo.pdf')  # still listed after the award
        self.client.force_login(self.tm)
        self.assertNotContains(self.client.get(f'/projects/{p.pk}/?tab=4'), 'signed_wo.pdf')
        self.assertEqual(self.client.get(f'/projects/{p.pk}/files/{v.pk}/').status_code, 404)


class BaselineAttachment(Base):
    def test_baseline_file_is_only_attached_and_rows_are_typed(self):
        p = self.to_stage(Stage.BASELINE)
        self.client.force_login(self.tm)
        r = self.client.post(f'/projects/{p.pk}/upload/', {'kind': 'BASELINE', 'file': SimpleUploadedFile('kickoff.docx', docx_bytes())})
        self.assertEqual(r['Location'], f'/projects/{p.pk}/?tab=5')  # no review page
        v = p.documents.get(kind='BASELINE').versions.get()
        self.assertIsNone(v.extracted)
        b = p.baselines.get(status='DRAFT')
        lines_before = list(b.lines.values_list('milestone_name', 'role', 'hours'))
        page = self.client.get(f'/projects/{p.pk}/?tab=5')
        self.assertContains(page, 'kickoff.docx')
        self.assertNotContains(page, 'Download the empty Baseline')
        self.assertEqual(list(b.lines.values_list('milestone_name', 'role', 'hours')), lines_before)  # nothing taken from the file
        start, due1, due2 = self.day(40).isoformat(), self.day(-20).isoformat(), self.day(-60).isoformat()
        W.save_baseline(self.tm, p, rows(('Set-up', start, due1, 'Data Manager', 30, self.tech.pk), ('', '', '', 'Data Entry', 20, self.mem.pk),
                                         ('Analysis', due1, due2, 'Biostatistician', 40, self.tech.pk)))
        W.submit_baseline(self.tm, p)
        self.assertEqual(p.baselines.get(status='SUBMITTED').document_id, v.pk)  # the version keeps a link to the file
        W.decide_baseline(self.gm, p, True)
        self.assertContains(self.client.get(f'/projects/{p.pk}/?tab=5'), 'kickoff.docx')  # still listed, read-only
        self.client.force_login(self.mem)
        r = self.client.post(f'/projects/{p.pk}/upload/', {'kind': 'BASELINE', 'file': SimpleUploadedFile('x.docx', docx_bytes())}, follow=True)
        self.assertEqual(p.documents.get(kind='BASELINE').versions.count(), 1)  # members cannot attach


class CloseoutAttachment(Base):
    def closeout_project(self):
        p = self.to_stage(Stage.EXECUTION)
        for m in p.milestones.all():
            self.work(p, m)
            W.complete_milestone(self.tm, p, m.pk, self.day(1).isoformat())
        W.start_closeout(self.tm, p)
        return self.refresh(p)

    def test_closeout_files_are_attachments_with_money_rule(self):
        p = self.to_stage(Stage.EXECUTION)
        self.client.force_login(self.tech)
        r = self.client.post(f'/projects/{p.pk}/upload/', {'kind': 'CLOSEOUT', 'file': SimpleUploadedFile('early.pdf', pdf_bytes())}, follow=True)
        self.assertContains(r, 'only while the project is in Closeout')
        p = self.closeout_project()
        r = self.client.post(f'/projects/{p.pk}/upload/', {'kind': 'CLOSEOUT', 'file': SimpleUploadedFile('lessons.pdf', pdf_bytes())})
        self.assertEqual(r['Location'], f'/projects/{p.pk}/?tab=7')
        tech_file = p.documents.get(kind='CLOSEOUT').versions.get()
        self.assertIsNone(tech_file.extracted)
        self.assertNotContains(self.client.get(f'/projects/{p.pk}/?tab=7'), '/forms/')
        self.client.force_login(self.fin)
        self.client.post(f'/projects/{p.pk}/upload/', {'kind': 'CLOSEFIN', 'file': SimpleUploadedFile('invoice.pdf', pdf_bytes())})
        fin_file = p.documents.get(kind='CLOSEFIN').versions.get()
        page = self.client.get(f'/projects/{p.pk}/?tab=7')
        self.assertContains(page, 'lessons.pdf')
        self.assertContains(page, 'invoice.pdf')
        self.client.force_login(self.tm)  # sees the technical file, never the financial one
        page = self.client.get(f'/projects/{p.pk}/?tab=7')
        self.assertContains(page, 'lessons.pdf')
        self.assertNotContains(page, 'invoice.pdf')
        self.assertEqual(self.client.get(f'/projects/{p.pk}/files/{fin_file.pk}/').status_code, 404)
        self.assertEqual(self.client.post(f'/projects/{p.pk}/upload/', {'kind': 'CLOSEFIN', 'file': SimpleUploadedFile('x.pdf', pdf_bytes())}).status_code, 404)
        W.close_technical(self.tech, p, {'milestones', 'deliverables', 'documents'})
        W.close_financial(self.fin, p, {'hours', 'reconciled'}, 'Paid')
        W.close_project(self.pmo, p)
        self.client.force_login(self.tech)
        r = self.client.post(f'/projects/{p.pk}/upload/', {'kind': 'CLOSEOUT', 'file': SimpleUploadedFile('late.pdf', pdf_bytes())}, follow=True)
        self.assertContains(r, 'only while the project is in Closeout')
        page = self.client.get(f'/projects/{p.pk}/?tab=8')
        self.assertContains(page, 'lessons.pdf')  # still listed after closing, read-only
        self.assertNotContains(page, 'Attach a new version')


class VarianceDisplay(Base):
    def test_no_actual_or_variance_columns(self):
        p = self.to_stage(Stage.EXECUTION)
        self.client.force_login(self.tm)
        m = p.milestones.get(name='Set-up')
        W.save_hours(self.mem, {(m.pk, 'Data Entry', self.day(1)): '5'})
        page = self.client.get(f'/projects/{p.pk}/?tab=6').content.decode()
        for gone in ('>Actual<', '>Variance<', '-15 h'):
            self.assertNotIn(gone, page)
        self.assertIn('<td class="r">45</td>', page)  # remaining: 50 planned, 5 recorded


class ExecutionTable(Base):
    def test_single_role_one_row_and_closed_project_has_no_notes_or_forms(self):
        p = self.to_stage(Stage.EXECUTION)
        self.client.force_login(self.admin)
        page = self.client.get(f'/projects/{p.pk}/?tab=6').content.decode()
        row = page[page.index('↳</span> Set-up output'):].split('</tr>')[0]  # one row per deliverable, with its roles and people
        self.assertIn('Data Manager · ', row)
        self.assertIn('Data Entry · ', row)
        self.assertNotIn('padding-left:18px', page)  # no separate role rows
        for m in p.milestones.all():
            self.work(p, m)
            W.complete_milestone(self.tm, p, m.pk, self.day(0).isoformat())
        W.start_closeout(self.tm, p)
        W.close_technical(self.tech, p, {'milestones', 'deliverables', 'documents'})
        W.close_financial(self.fin, p, {'hours', 'reconciled'}, 'Paid')
        W.close_project(self.pmo, p)
        page = self.client.get(f'/projects/{p.pk}/?tab=6').content.decode()
        self.assertNotIn('The project is heading', page)
        self.assertNotIn('Add cost', page)


class RoleChoices(Base):
    def test_role_suggestions_include_standard_titles_and_used_roles(self):
        p = self.to_stage(Stage.TECHNICAL)
        W.assign_team(self.tm, p, self.tm.pk, [self.tech.pk])
        self.client.force_login(self.tech)
        page = self.client.get(f'/projects/{p.pk}/?tab=1').content.decode()
        for role in ('Data Scientist', 'IT Administrator', 'Finance Manager', 'Data Manager'):
            self.assertIn(f'<option>{role}</option>', page)  # standard, a user's job title, and both
        self.assertEqual(page.count('<option>Data Manager</option>'), 1)  # no duplicates


class AssignedOnly(Base):
    def test_people_see_only_projects_they_are_assigned_to(self):
        from projects.access import visible
        p = self.to_stage(Stage.EXECUTION)  # bd owner; tm manager; tech, mem, fin on the team
        other = W.create_project(self.bd, 'Other client work', 'Other')
        W.save_intake(self.bd, other, {**FIRST, 'scope': 'y', 'department': self.dm})
        W.submit_intake(self.bd, other)
        from tests.helpers import person
        outsider = person('fin2', 'finance', title='Accountant')
        tm2 = person('tm2', 'technical_manager', title='Technical Manager')
        names = lambda u: sorted(visible(u).values_list('name', flat=True))
        self.assertEqual(names(self.fin), ['Asthma registry'])  # on the team
        self.assertEqual(names(outsider), [])  # Finance, but not on any team
        self.assertEqual(names(self.tech), ['Asthma registry'])
        self.assertEqual(names(tm2), ['Other client work'])  # only the new intake waiting for a technical manager
        for u in (self.admin, self.pmo, self.gm):
            self.assertEqual(names(u), ['Asthma registry', 'Other client work'])
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(f'/projects/{p.pk}/').status_code, 404)
        # a manager who sees a waiting intake through the queue may assign its team, nothing else
        from projects.access import may_act
        self.assertTrue(may_act(tm2, other, 'team.assign'))
        self.assertFalse(may_act(tm2, other, 'plan.edit'))
        W.assign_team(tm2, other, tm2.pk, [])
        self.assertTrue(may_act(tm2, other, 'plan.edit'))
        self.assertEqual(names(self.tm), ['Asthma registry'])  # the first manager no longer sees the intake once it is taken

    def test_emails_reach_only_people_on_the_project(self):
        from core.models import Notification
        from tests.helpers import person
        outsider = person('fin2', 'finance', title='Accountant')
        p = self.to_stage(Stage.EXECUTION)
        award = Notification.objects.get(project=p, event='step_4')  # Finance is ticked on the Award row
        self.assertIn('fin@example.test', award.recipients)
        self.assertNotIn('fin2@example.test', award.recipients)


class DeputyGMAccess(Base):
    def test_deputy_gm_has_the_same_access_as_admin(self):
        from accounts.models import Role
        from accounts.permissions import ALL
        self.assertEqual(sorted(self.gm.permission_codes), sorted(ALL))
        for url in ('/admin/users/', '/audit/', '/admin/settings/', '/notifications/'):
            self.client.force_login(self.gm)
            self.assertEqual(self.client.get(url).status_code, 200, url)
        from core.audit import record
        record(self.bd, 'rate_set', 'Money entry for the test', has_money=True)
        self.assertContains(self.client.get('/audit/'), 'Money entry for the test')  # money entries are visible too
        role = Role.objects.get(code='deputy_gm')
        role.permissions = ['reports.view']
        role.save()
        self.assertEqual(sorted(Role.objects.get(code='deputy_gm').permissions), sorted(ALL))  # cannot be reduced
        self.client.force_login(self.admin)
        page = self.client.get('/admin/users/').content.decode()
        self.assertIn('The Admin and Deputy GM roles always keep every permission', page)


class FirstInteraction(Base):
    def test_page_saves_details_and_file_together(self):
        from tests.files import docx_bytes
        p = W.create_project(self.bd, 'Page test', 'Nile Pharma')
        self.client.force_login(self.bd)
        page = self.client.get(f'/projects/{p.pk}/?tab=0').content.decode()
        for text in ('First Interaction', 'Client representative', 'RFB requested?', 'data-when="rfb_requested=yes"'):
            self.assertIn(text, page)
        self.assertNotIn('Project intake', page)
        f = SimpleUploadedFile('intake.docx', docx_bytes(), 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')
        self.client.post(f'/projects/{p.pk}/do/intake_save/', {**FIRST, 'client': 'Nile Pharma', 'scope': 'Sites', 'department': self.dm.pk, 'file': f})
        p.refresh_from_db()
        self.assertEqual((p.client_rep, p.contact_email, p.rfb_requested, str(p.rfb_due)), ('Dr Sara Zqx', 'sara@client.test', True, '2026-02-01'))
        self.assertTrue(p.documents.filter(kind='INTAKE', versions__isnull=False).exists())


class ProposalUpload(Base):
    def test_proposal_step_has_the_upload_and_no_plan_check(self):
        from tests.files import pdf_bytes
        p = self.to_stage(Stage.PROPOSAL)
        self.client.force_login(self.bd)
        page = self.client.get(f'/projects/{p.pk}/?tab=3').content.decode()
        self.assertIn('Upload the Proposal', page)
        self.assertNotIn('Plan Check', page)  # not on the route any more
        self.assertIn('Proposal', self.client.get(f'/projects/{p.pk}/?tab=2').content.decode())  # an old link opens the Proposal
        f = SimpleUploadedFile('proposal.pdf', pdf_bytes(), 'application/pdf')
        r = self.client.post(f'/projects/{p.pk}/upload/', {'kind': 'PROPOSAL', 'file': f})
        self.assertEqual(r['Location'], f'/projects/{p.pk}/?tab=3')
        self.assertIn('proposal.pdf', self.client.get(f'/projects/{p.pk}/?tab=3').content.decode())
        self.client.force_login(self.tech)  # no money role: no proposal files
        self.assertNotIn('proposal.pdf', self.client.get(f'/projects/{p.pk}/?tab=3').content.decode())


class ProposalFollowUp(Base):
    def test_three_inputs_move_to_award_and_reminders(self):
        from datetime import timedelta
        from django.utils import timezone
        from core.models import Notification
        from core.reminders import follow_ups
        p = self.to_stage(Stage.PROPOSAL)
        self.client.force_login(self.bd)
        page = self.client.get(f'/projects/{p.pk}/?tab=3').content.decode()
        for text in ('Submitted by Business Development?', 'Submission date', 'Next follow-up date', 'Move to Award'):
            self.assertIn(text, page)
        self.assertNotIn('Total amount', page)
        with self.assertRaisesRegex(RuleError, 'Submitted by Business Development'):
            W.send_proposal(self.bd, p)
        today = timezone.localdate()
        r = self.client.post(f'/projects/{p.pk}/do/submission/', {'submitted': 'yes', 'submitted_on': today.isoformat()}, follow=True)
        self.assertContains(r, 'The BD Director must approve the proposal')  # not before the approval
        self.approve_proposal(p)
        self.client.post(f'/projects/{p.pk}/do/submission/', {'submitted': 'yes', 'submitted_on': today.isoformat(),
                                                             'next_follow_up': (today + timedelta(days=3)).isoformat()})
        p = self.refresh(p)
        self.assertEqual((p.proposal_submitted, p.proposal_submitted_on), (True, today))
        self.assertEqual(follow_ups(), 0)  # three days away: not yet
        self.assertEqual(follow_ups(today + timedelta(days=2)), 1)  # the day before
        self.assertEqual(follow_ups(today + timedelta(days=2)), 0)  # only once per date
        n = Notification.objects.get(project=p, event='follow_up')
        self.assertIn('bd@example.test', n.recipients)
        self.assertIn('tomorrow', n.subject)
        W.send_proposal(self.bd, p)
        p = self.refresh(p)
        self.assertEqual(p.stage, Stage.AWARD)
        W.save_submission(self.bd, p, {'next_follow_up': (today + timedelta(days=1)).isoformat()})  # a new date during Award
        self.assertEqual(follow_ups(), 1)
        W.save_submission(self.bd, p, {'next_follow_up': (today + timedelta(days=1)).isoformat()})
        self.assertEqual(follow_ups(), 0)  # same date: already reminded
        W.decide(self.bd, p, 'yes', today.isoformat())
        p = self.refresh(p)
        p.next_follow_up, p.follow_up_reminded = today + timedelta(days=1), None
        p.save()
        self.assertEqual(follow_ups(), 0)  # awarded: no more reminders


class RevisionDraftVisible(Base):
    def test_unsubmitted_revision_is_shown_and_can_be_submitted_from_the_panel(self):
        from core.models import Notification
        p = self.to_stage(Stage.EXECUTION)
        W.start_revision(self.tm, p)
        self.client.force_login(self.tm)
        page = self.client.get(f'/projects/{p.pk}/?tab=6').content.decode()
        self.assertIn('Baseline version 2 is a draft and has not been submitted yet', page)
        self.assertIn('Submit baseline v2 for approval', page)
        page = self.client.get(f'/projects/{p.pk}/?tab=5').content.decode()
        self.assertLess(page.index('Submit version 2 for approval'), page.index('Baseline &amp; Kick-off Pack'))  # above the attachments
        self.client.post(f'/projects/{p.pk}/do/baseline_submit/')
        self.assertEqual(p.baselines.get(version=2).status, 'SUBMITTED')
        n = Notification.objects.filter(project=p, event='baseline_submitted').latest('id')
        self.assertIn('tm@example.test', n.recipients)
        page = self.client.get(f'/projects/{p.pk}/?tab=6').content.decode()
        self.assertIn("waiting for the Technical Manager", page)


class DashboardCharts(Base):
    def test_timing_and_department_charts(self):
        p = self.to_stage(Stage.EXECUTION)
        first = p.milestones.get(name='Set-up')
        W.save_hours(self.mem, {(first.pk, first.deliverables.get().pk, 'Data Entry', self.day(1)): '6'})
        first.due = self.day(-3)  # finished before its due date
        first.save()
        W.complete_milestone(self.tm, p, first.pk, self.day(0).isoformat())
        self.client.force_login(self.admin)
        page = self.client.get('/dashboard/').content.decode()
        self.assertIn('Milestones: early, on time or overdue', page)
        self.assertIn('data-tip="Early: 1 milestone (100%)"', page)
        self.assertIn('Planned and actual hours by department', page)
        self.assertIn(self.dm.name, page)
        self.assertIn('Data Entry Specialist', page)  # actual hours split by the job title of who recorded them
        self.assertIn('>6 h<', page)


class ReportDeviation(Base):
    def test_hours_report_shows_forecast_and_deviation(self):
        p = self.to_stage(Stage.EXECUTION)
        first = p.milestones.get(name='Set-up')  # 50 h planned
        self.work(p, first)  # 2 h
        W.complete_milestone(self.tm, p, first.pk, self.day(0).isoformat())
        self.client.force_login(self.admin)
        page = self.client.get('/reports/?by=milestone').content.decode()
        self.assertIn('>Deviation<', page)
        self.assertIn('-48 h (-96%)', page)  # completed with 2 of 50 h: it finished 48 h under the plan
        self.assertIn('0 h (0%)', page)  # Analysis, not started: forecast is its plan
