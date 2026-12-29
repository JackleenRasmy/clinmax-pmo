"""The Deputy GM has the same access as Admin: every permission, now and in future."""
from django.db import migrations


def forward(apps, schema_editor):
    from accounts.permissions import ALL
    Role = apps.get_model('accounts', 'Role')
    Role.objects.filter(code='deputy_gm').update(permissions=list(ALL))


class Migration(migrations.Migration):
    dependencies = [('accounts', '0003_deputy_gm_users_audit')]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
