"""One notification rule per route step. Each new rule starts with the roles that were ticked on the old general
'Route step completed' rule plus those of the old rule for the same moment, so nobody stops being told."""
from django.db import migrations

STEPS = {
    'step_0': ('Intake completed (sent to Technical)', ['deputy_gm', 'technical_manager'], 'intake_submitted'),
    'step_1': ('Technical Review completed (plan sent to Business Development)', ['deputy_gm', 'technical_manager', 'bd'], 'plan_submitted'),
    'step_2': ('Plan Check completed (plan accepted)', ['deputy_gm', 'technical_manager'], None),
    'step_3': ('Proposal completed (sent to the client)', ['deputy_gm', 'technical_manager'], None),
    'step_4': ('Award completed: awarded', ['deputy_gm', 'technical_manager', 'finance', 'pmo'], 'project_awarded'),
    'step_not_awarded': ('Award completed: not awarded', ['deputy_gm', 'technical_manager', 'pmo'], 'project_not_awarded'),
    'step_5': ('Baseline completed (approved, execution starts)', ['deputy_gm', 'technical_manager', 'technical', 'member', 'pmo', 'bd'], 'baseline_approved'),
    'step_6': ('Execution completed (closeout starts)', ['deputy_gm', 'technical_manager'], None),
    'step_7': ('Closeout completed (project closed)', ['deputy_gm', 'technical_manager', 'bd', 'finance', 'pmo'], 'project_closed'),
}
REPLACED = ['intake_submitted', 'plan_submitted', 'project_awarded', 'project_not_awarded', 'project_closed', 'step_completed']


def forward(apps, schema_editor):
    Rule = apps.get_model('core', 'NotificationRule')
    Role = apps.get_model('accounts', 'Role')
    general = Rule.objects.filter(event='step_completed').first()
    if not Rule.objects.exists():
        return  # a new database: setup_pmo creates the rules with their default roles
    for event, (label, defaults, old_event) in STEPS.items():
        if Rule.objects.filter(event=event).exists():
            continue
        old = Rule.objects.filter(event=old_event).first() if old_event else None
        codes = set(general.roles.values_list('code', flat=True)) if general else set(defaults)
        if old:
            codes |= set(old.roles.values_list('code', flat=True))
        extra = ', '.join(e for e in [general.extra_emails if general else '', old.extra_emails if old else ''] if e)
        enabled = (general.enabled if general else True) or bool(old and old.enabled)
        rule = Rule.objects.create(event=event, label=label, enabled=enabled, mandatory=False, extra_emails=extra[:1000])
        rule.roles.set(Role.objects.filter(code__in=codes))
    Rule.objects.filter(event__in=REPLACED).delete()
    Rule.objects.filter(event='baseline_approved').update(label='Baseline revision approved')


class Migration(migrations.Migration):
    dependencies = [('core', '0001_initial'), ('accounts', '0001_initial')]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
