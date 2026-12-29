"""Projects are shown only to the people assigned to them; Admin, PMO and Deputy GM keep seeing every project.
Technical Managers also see new intakes that are waiting for a technical manager, so someone can pick them up."""
from django.db import migrations

CHANGES = {
    'bd': ({'projects.view_all'}, set()),
    'technical_manager': ({'projects.view_submitted'}, {'projects.view_queue'}),
    'technical': ({'projects.view_queue'}, set()),
    'finance': ({'projects.view_financial'}, set()),
}


def forward(apps, schema_editor):
    Role = apps.get_model('accounts', 'Role')
    for code, (remove, add) in CHANGES.items():
        role = Role.objects.filter(code=code).first()
        if role:
            role.permissions = sorted((set(role.permissions) - remove) | add)
            role.save()


class Migration(migrations.Migration):
    dependencies = [('accounts', '0001_initial')]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
