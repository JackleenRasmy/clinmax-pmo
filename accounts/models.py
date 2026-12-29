from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone
from django.utils.functional import cached_property

from .permissions import ALL, FULL_ACCESS


class Role(models.Model):
    code = models.SlugField(unique=True)
    name = models.CharField(max_length=80, unique=True)
    permissions = models.JSONField(default=list)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return self.name

    def save(self, *a, **kw):
        # Admin and Deputy GM always keep every permission, so nobody can lock the system out or reduce them by mistake.
        self.permissions = list(ALL) if self.code in FULL_ACCESS else [p for p in ALL if p in self.permissions]
        super().save(*a, **kw)


class Department(models.Model):
    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class User(AbstractUser):
    full_name = models.CharField(max_length=150)
    title = models.CharField('Job title', max_length=80, blank=True)
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT)
    roles = models.ManyToManyField(Role, blank=True, related_name='users')
    must_change = models.BooleanField(default=True)
    failed_logins = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['full_name', 'username']

    def __str__(self):
        return self.full_name or self.username

    @property
    def anonymous_label(self):
        return f'{self.title or "Staff"} #{self.pk:03d}'

    def label_for(self, viewer):
        """Names are for managers and the person themselves; everybody else sees a title and an ID."""
        if viewer is not None and (viewer.pk == self.pk or viewer.has('names.view')):
            return str(self)
        return self.anonymous_label

    @cached_property
    def permission_codes(self):
        return {p for perms in self.roles.values_list('permissions', flat=True) for p in perms}

    def has(self, code):
        return self.is_active and code in self.permission_codes

    @property
    def is_locked(self):
        return bool(self.locked_until and self.locked_until > timezone.now())
