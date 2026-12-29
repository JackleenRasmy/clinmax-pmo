"""Creates roles, departments, notification rules and the first administrator. Safe to run again."""
import secrets
import string

from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.models import Department, Role, User
from accounts.permissions import ROLES
from core.models import NotificationRule, Settings
from core.notify import EVENTS

DEPARTMENTS = [('DM', 'Data Management'), ('BS', 'Biostatistics'), ('MW', 'Medical Writing'), ('CO', 'Clinical Operations'),
               ('PV', 'Pharmacovigilance')]


def prepare():
    for code, (name, perms) in ROLES.items():
        Role.objects.get_or_create(code=code, defaults={'name': name, 'permissions': perms})
    for code, name in DEPARTMENTS:
        Department.objects.get_or_create(code=code, defaults={'name': name})
    for event, (label, mandatory, roles) in EVENTS.items():
        rule, made = NotificationRule.objects.get_or_create(event=event, defaults={'label': label, 'mandatory': mandatory})
        if made:
            rule.roles.set(Role.objects.filter(code__in=roles))
    Settings.get()


class Command(BaseCommand):
    help = 'Prepare a new PMO database'

    def add_arguments(self, parser):
        parser.add_argument('--admin', default='admin', help='Username of the first administrator')

    @transaction.atomic
    def handle(self, *a, **o):
        prepare()
        if not User.objects.filter(roles__code='admin').exists():
            pw = ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(10)) + '7a'
            u = User.objects.create(username=o['admin'], full_name='System Administrator', title='IT Administrator', must_change=True)
            u.set_password(pw)
            u.save()
            u.roles.set(Role.objects.filter(code='admin'))
            self.stdout.write(self.style.WARNING(f'Administrator "{u.username}" created. Temporary password: {pw}'))
            self.stdout.write('It must be changed at first sign-in. It is not shown again.')
        self.stdout.write(self.style.SUCCESS('PMO setup complete.'))
