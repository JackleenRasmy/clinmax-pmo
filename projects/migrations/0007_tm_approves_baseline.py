"""The project's technical manager approves baselines (it was the Deputy GM): the Technical Manager role gets the
permission, and the approval request e-mail goes to the technical manager."""
from django.db import migrations


def forward(apps, schema_editor):
    Role = apps.get_model('accounts', 'Role')
    tm = Role.objects.filter(code='technical_manager').first()
    if tm and 'baseline.approve' not in tm.permissions:
        tm.permissions = list(tm.permissions) + ['baseline.approve']
        tm.save(update_fields=['permissions'])
    rule = apps.get_model('core', 'NotificationRule').objects.filter(event='baseline_submitted').first()
    if rule and tm:
        rule.roles.set([tm])


class Migration(migrations.Migration):
    dependencies = [('projects', '0006_no_plan_check'), ('accounts', '0004_deputy_gm_full_access')]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
