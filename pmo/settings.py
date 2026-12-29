"""PMO system settings. Every environment-specific value comes from the environment or .env (see .env.example)."""
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path):
    if not path.exists():
        return
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(BASE_DIR / '.env')


def env(name, default=''):
    """A value from the environment or .env; an empty line counts as not set, so the default applies."""
    value = os.environ.get(name, '').strip()
    return value if value else default


def env_bool(name, default=False):
    return env(name, str(default)).lower() in ('1', 'true', 'yes', 'on')


def env_list(name, default=''):
    return [v.strip() for v in env(name, default).split(',') if v.strip()]


# Database, uploads and the generated secret key live here; never under a web-served folder.
DATA_DIR = Path(env('PMO_DATA_DIR', BASE_DIR / 'data'))
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR = DATA_DIR / 'uploads'
MAX_UPLOAD_MB = int(env('PMO_MAX_UPLOAD_MB', '25'))

SECRET_KEY = env('DJANGO_SECRET_KEY', '')
if not SECRET_KEY:
    _key = DATA_DIR / 'secret_key.txt'
    if not _key.exists():
        from django.core.management.utils import get_random_secret_key
        _key.write_text(get_random_secret_key(), encoding='utf-8')
    SECRET_KEY = _key.read_text(encoding='utf-8').strip()

DEBUG = env_bool('DJANGO_DEBUG')
ALLOWED_HOSTS = env_list('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1')
CSRF_TRUSTED_ORIGINS = env_list('DJANGO_CSRF_TRUSTED_ORIGINS')

INSTALLED_APPS = [
    'django.contrib.auth', 'django.contrib.contenttypes', 'django.contrib.sessions', 'django.contrib.messages',
    'whitenoise.runserver_nostatic', 'django.contrib.staticfiles',
    'core', 'accounts', 'projects', 'documents', 'planning', 'finance', 'baseline', 'execution', 'closeout', 'web',
]
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'accounts.middleware.AccessMiddleware',
    'core.reminders.ReminderMiddleware',
]
ROOT_URLCONF = 'pmo.urls'
WSGI_APPLICATION = 'pmo.wsgi.application'
TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates', 'DIRS': [], 'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.request', 'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages', 'web.context.navigation', 'web.context.assets']},
}]

if env('PMO_DB_NAME'):
    DATABASES = {'default': {
        'ENGINE': 'django.db.backends.postgresql', 'NAME': env('PMO_DB_NAME'),
        'USER': env('PMO_DB_USER', ''), 'PASSWORD': env('PMO_DB_PASSWORD', ''),
        'HOST': env('PMO_DB_HOST', 'localhost'), 'PORT': env('PMO_DB_PORT', '5432'),
        'CONN_MAX_AGE': 60}}
else:
    # IMMEDIATE: a transaction takes the write lock at its start, so two requests cannot both pass the same check.
    DATABASES = {'default': {
        'ENGINE': 'django.db.backends.sqlite3', 'NAME': DATA_DIR / 'db.sqlite3',
        'OPTIONS': {'timeout': 20, 'transaction_mode': 'IMMEDIATE', 'init_command': 'PRAGMA journal_mode=WAL;'}}}

AUTH_USER_MODEL = 'accounts.User'
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'accounts.validators.PasswordRule'},
]
LOGIN_URL = '/login/'
LOGIN_REDIRECT_URL = '/'

SESSION_COOKIE_NAME = 'pmo_session'
CSRF_COOKIE_NAME = 'pmo_csrf'
SESSION_COOKIE_AGE = 8 * 3600
SESSION_SAVE_EVERY_REQUEST = True
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = env_bool('DJANGO_SECURE_COOKIES')
SESSION_COOKIE_SAMESITE = CSRF_COOKIE_SAMESITE = 'Lax'
X_FRAME_OPTIONS = 'DENY'
SECURE_REFERRER_POLICY = 'same-origin'
if env_bool('DJANGO_BEHIND_HTTPS_PROXY'):
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

EMAIL_HOST = env('EMAIL_HOST', '')
EMAIL_PORT = int(env('EMAIL_PORT', '587'))
EMAIL_HOST_USER = env('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = env('EMAIL_HOST_PASSWORD', '')
# Port 465 uses a direct SSL connection; port 587 uses TLS (STARTTLS). Only one of the two can be on.
EMAIL_USE_SSL = env_bool('EMAIL_USE_SSL', EMAIL_PORT == 465)
EMAIL_USE_TLS = env_bool('EMAIL_USE_TLS', not EMAIL_USE_SSL) and not EMAIL_USE_SSL
EMAIL_TIMEOUT = 20
DEFAULT_FROM_EMAIL = env('DEFAULT_FROM_EMAIL', EMAIL_HOST_USER or 'pmo@localhost')
# Without an SMTP host, notifications are recorded and held; nothing is lost and nothing is sent.
EMAIL_CONFIGURED = bool(EMAIL_HOST)
SITE_URL = env('PMO_SITE_URL', 'http://localhost:8790').rstrip('/')

LANGUAGE_CODE = 'en-gb'
TIME_ZONE = env('PMO_TIME_ZONE', 'Africa/Cairo')
USE_TZ = True
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATIC_ROOT.mkdir(exist_ok=True)  # whitenoise expects it; collectstatic fills it for production
WHITENOISE_USE_FINDERS = True
# Re-read static files on every request while developing with runserver; otherwise a style or script changed after the
# server started is sent cut off at its old size. `manage.py serve` keeps the fast mode (files change only on restart).
WHITENOISE_AUTOREFRESH = DEBUG or 'runserver' in sys.argv
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 20000

LOGGING = {
    'version': 1, 'disable_existing_loggers': False,
    'handlers': {'console': {'class': 'logging.StreamHandler'}},
    'root': {'handlers': ['console'], 'level': 'WARNING'},
    'loggers': {'pmo': {'handlers': ['console'], 'level': 'INFO', 'propagate': False}},
}
