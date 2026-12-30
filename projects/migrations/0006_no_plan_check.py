"""The Plan Check step is removed: a project waiting there moves on to the Proposal, its plan counts as accepted,
and the step's e-mail rule goes away."""
from django.db import migrations


def forward(apps, schema_editor):
    Project = apps.get_model('projects', 'Project')
    Plan = apps.get_model('planning', 'Plan')
    for p in Project.objects.filter(stage=2):
        Plan.objects.filter(project=p, status='SUBMITTED').update(status='ACCEPTED')
        p.stage = 3
        p.save(update_fields=['stage'])
    apps.get_model('core', 'NotificationRule').objects.filter(event='step_2').delete()


class Migration(migrations.Migration):
    dependencies = [('projects', '0005_change_request'), ('planning', '0003_plan_duration_weeks'), ('core', '0002_step_rules')]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
