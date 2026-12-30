"""Permission catalogue and the default roles. Roles are editable in Admin > Roles; the catalogue is code."""

CATALOGUE = [
    ('Project access', [
        ('projects.view_all', 'See every project'),
        ('projects.view_submitted', 'See every project once its intake is submitted'),
        ('projects.view_queue', 'See new intakes waiting for a technical manager (to assign the team)'),
        ('projects.view_financial', 'See every project from the financial proposal onwards'),
        ('names.view', 'See staff names (others see titles and IDs)'),
    ]),
    ('Intake and proposal', [
        ('intake.edit', 'Create intakes and upload intake documents'),
        ('intake.submit', 'Submit the intake to Technical'),
        ('proposal.edit', 'Upload and edit Financial Proposals'),
        ('proposal.decide', 'Send the proposal and record the client decision'),
        ('proposal.approve', 'Approve or return the proposal before it goes to the client'),
    ]),
    ('Technical', [
        ('team.assign', 'Assign the project team and start the technical review'),
        ('plan.edit', 'Prepare and submit Operational Plans'),
        ('plan.approve', 'Approve or return Operational Plans'),
        ('baseline.edit', 'Prepare baselines and revisions'),
        ('baseline.approve', 'Approve or reject baselines and revisions'),
        ('milestone.update', 'Update milestone status and progress'),
    ]),
    ('Hours', [
        ('hours.log', 'Record own working hours'),
        ('hours.view_all', 'See working hours per person'),
    ]),
    ('Money', [
        ('finance.view', 'See proposals and amounts'),
        ('finance.edit', 'Maintain financial records'),
    ]),
    ('Closeout', [
        ('closeout.start', 'Move a project to Closeout'),
        ('closeout.technical', 'Complete technical closeout'),
        ('closeout.financial', 'Complete financial closeout'),
        ('project.close', 'Mark a project Closed'),
        ('project.hold', 'Hold, resume or terminate a project'),
    ]),
    ('System', [
        ('reports.view', 'See dashboards and reports'),
        ('audit.view', 'See the audit trail'),
        ('admin.users', 'Manage users and roles'),
        ('admin.settings', 'Manage settings and notifications'),
    ]),
]
ALL = [code for _, perms in CATALOGUE for code, _ in perms]
FULL_ACCESS = ('admin', 'deputy_gm')  # these roles always have every permission

ROLES = {
    'admin': ('Admin', ALL),
    'pmo': ('PMO', ['projects.view_all', 'names.view', 'team.assign', 'baseline.edit', 'milestone.update',
                    'hours.view_all', 'closeout.start', 'project.close', 'project.hold', 'reports.view', 'audit.view']),
    'deputy_gm': ('Deputy GM', ALL),
    'bd': ('Business Development', ['intake.edit', 'intake.submit', 'proposal.edit',
                                    'proposal.decide', 'finance.view', 'reports.view']),
    'bd_director': ('BD Director', ['intake.edit', 'intake.submit', 'proposal.edit', 'proposal.decide', 'proposal.approve',
                                    'projects.view_financial', 'names.view', 'finance.view', 'reports.view']),
    'technical_manager': ('Technical Manager', ['projects.view_queue', 'names.view', 'team.assign', 'plan.edit',
                                                'baseline.edit', 'baseline.approve', 'milestone.update', 'hours.log', 'hours.view_all',
                                                'closeout.start', 'closeout.technical', 'reports.view']),
    'technical': ('Technical Team', ['plan.edit', 'milestone.update', 'hours.log',
                                     'closeout.technical', 'reports.view']),
    'finance': ('Financial Team', ['finance.view', 'finance.edit', 'closeout.financial',
                                   'reports.view']),
    'member': ('Project Team Member', ['hours.log']),
}
