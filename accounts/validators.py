import re

from django.core.exceptions import ValidationError

RULE = 'Use at least 10 characters with letters and digits.'


class PasswordRule:
    def validate(self, password, user=None):
        if len(password) < 10 or not re.search(r'[A-Za-z]', password) or not re.search(r'\d', password):
            raise ValidationError(RULE, code='password_rule')

    def get_help_text(self):
        return RULE
