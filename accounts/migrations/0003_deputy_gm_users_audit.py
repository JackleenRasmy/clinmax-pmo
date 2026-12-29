"""The Deputy GM can manage users and roles and read the audit trail."""
from django.db import migrations


def forward(apps, schema_editor):
    Role = apps.get_model('accounts', 'Role')
    role = Role.objects.filter(code='deputy_gm').first()
    if role:
        role.permissions = sorted(set(role.permissions) | {'audit.view', 'admin.users'})
        role.save()


class Migration(migrations.Migration):
    dependencies = [('accounts', '0002_assigned_projects_only')]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
