from django.conf import settings
from django.shortcuts import redirect

from core.audit import current_ip

OPEN = ('/login/', '/static/')


class AccessMiddleware:
    """Everything needs sign-in; a temporary password must be changed before anything else."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = current_ip.set(request.META.get('REMOTE_ADDR') or None)
        try:
            if not request.path.startswith(OPEN):
                if not request.user.is_authenticated:
                    return redirect(f'{settings.LOGIN_URL}?next={request.path}')
                if request.user.must_change and request.path not in ('/password/', '/logout/'):
                    return redirect('/password/')
            response = self.get_response(request)
            if not request.path.startswith('/static/'):
                response.setdefault('Cache-Control', 'no-store')
                response.setdefault('Content-Security-Policy',
                                    "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                    "frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
            return response
        finally:
            current_ip.reset(token)
