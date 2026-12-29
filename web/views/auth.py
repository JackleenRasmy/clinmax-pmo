from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.models import User
from core.audit import record

MAX_FAILS, LOCK_MINUTES = 5, 15


def login_view(request):
    error, username = '', ''
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        u = User.objects.filter(username__iexact=username).first()
        if u and u.is_locked:
            error = 'Too many wrong passwords. Try again in a few minutes, or ask your administrator.'
        else:
            user = authenticate(request, username=u.username if u else username, password=request.POST.get('password', ''))
            if user:
                user.failed_logins, user.locked_until = 0, None
                user.save(update_fields=['failed_logins', 'locked_until'])
                login(request, user)
                record(user, 'signed_in', 'Signed in')
                if user.must_change:
                    # A temporary password works for one sign-in only: it is cancelled now, and this session goes
                    # straight on to choosing a password. Leaving without one means asking the administrator for a new one.
                    user.set_unusable_password()
                    user.save(update_fields=['password'])
                    update_session_auth_hash(request, user)
                    record(user, 'temp_password_used', 'Used the temporary password (it no longer works)')
                nxt = request.GET.get('next', '/')
                return redirect(nxt if url_has_allowed_host_and_scheme(nxt, {request.get_host()}) else '/')
            error = 'Wrong username or password.'
            if u:
                u.failed_logins += 1
                if u.failed_logins >= MAX_FAILS:
                    u.locked_until, u.failed_logins = timezone.now() + timedelta(minutes=LOCK_MINUTES), 0
                    record(u, 'account_locked', 'Account locked after wrong passwords')
                u.save(update_fields=['failed_logins', 'locked_until'])
    return render(request, 'web/login.html', {'error': error, 'username': username})


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        record(request.user, 'signed_out', 'Signed out')
    logout(request)
    return redirect('/login/')


def password_view(request):
    errors = []
    if request.method == 'POST':
        u = request.user
        old, new, again = (request.POST.get(k, '') for k in ('old', 'new', 'again'))
        temporary = u.must_change  # signed in with a temporary password a moment ago: it is already cancelled
        if not temporary and not u.check_password(old):
            errors.append('The current password is wrong.')
        elif new != again:
            errors.append('The two new passwords are different.')
        elif not temporary and new == old:
            errors.append('Choose a password different from the current one.')
        else:
            try:
                validate_password(new, u)
            except ValidationError as e:
                errors += e.messages
        if not errors:
            u.set_password(new)
            u.must_change = False
            u.save()
            update_session_auth_hash(request, u)
            record(u, 'password_changed', 'Changed own password')
            messages.success(request, 'Your password is changed.')
            return redirect('/')
    return render(request, 'web/password.html', {'errors': errors})
