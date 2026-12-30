"""The BD Director approves proposals before they go to the client; the Deputy GM (full access) approves Operational Plans."""
from django.db import migrations


def forward(apps, schema_editor):
    from accounts.permissions import ALL, ROLES
    Role = apps.get_model('accounts', 'Role')
    name, perms = ROLES['bd_director']
    Role.objects.get_or_create(code='bd_director', defaults={'name': name, 'permissions': perms})
    Role.objects.filter(code__in=('admin', 'deputy_gm')).update(permissions=list(ALL))  # the two new approval permissions


class Migration(migrations.Migration):
    dependencies = [('accounts', '0004_deputy_gm_full_access')]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
