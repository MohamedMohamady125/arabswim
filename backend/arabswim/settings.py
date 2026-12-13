import os
import dj_database_url
from pathlib import Path
from datetime import timedelta

BASE_DIR = Path(__file__).resolve().parent.parent

# Fail safe: production (DEBUG off) is the default, and a real SECRET_KEY
# is mandatory outside local development.
DEBUG = os.environ.get('DEBUG', 'False') == 'True'

SECRET_KEY = os.environ.get('SECRET_KEY', '')
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = 'django-insecure-local-dev-only-key'
    else:
        raise RuntimeError('SECRET_KEY environment variable is required in production')

ALLOWED_HOSTS = [
    h.strip() for h in os.environ.get(
        'ALLOWED_HOSTS',
        '.railway.app,localhost,127.0.0.1',
    ).split(',') if h.strip()
]

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # Third party
    'rest_framework',
    'rest_framework_simplejwt.token_blacklist',
    'corsheaders',
    # Local apps
    'core',
    'swimmers',
    'championships',
    'records',
    'medals',
    'rankings',
    'calendar_app',
    'importer',
    'teams',
    'news',
    'market',
    'academies',
    'zones',
    'fame',
    'media_app',
    'qualifying_times',
    'sponsors',
    'coaches',
    'referees',
    'predictions',
    'analytics',
    'lab',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    # pre-launch: nothing on the API for visitors who are not signed in
    'core.prelaunch.PrelaunchLockMiddleware',
    'core.feature_gate.FeatureGateMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'arabswim.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'arabswim.wsgi.application'

if os.environ.get('DATABASE_URL'):
    DATABASES = {
        'default': dj_database_url.config(conn_max_age=600)
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

# Use database cache so all gunicorn workers share the same import sessions
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.db.DatabaseCache',
        'LOCATION': 'django_cache',
        # A single multi-meet Excel import stores one preview per meet — the
        # France special file alone is 2,224 — and re-uploads stack up, so a
        # 10k cap with the default cull (delete a THIRD of everything when
        # full) silently expired a quarter of an in-progress import's meets.
        # Postgres handles 100k small rows fine; cull gently (10%) when hit.
        'OPTIONS': {'MAX_ENTRIES': 100000, 'CULL_FREQUENCY': 10},
    }
}

AUTH_USER_MODEL = 'core.User'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
MEDIA_URL = '/media/'
# On Railway the container disk is wiped on every deploy — point MEDIA_ROOT at
# a mounted persistent volume (e.g. MEDIA_ROOT=/data/media) to keep uploads.
MEDIA_ROOT = Path(os.environ.get('MEDIA_ROOT', BASE_DIR / 'media'))
# Swimmer portraits are cut out onto white and centred on upload (core/cutout.py).
# Off while running tests (needs the model file); PORTRAIT_CUTOUT=0 turns it off.
import sys as _sys  # noqa: E402
PORTRAIT_CUTOUT = os.environ.get('PORTRAIT_CUTOUT', '1') != '0' and 'test' not in _sys.argv

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# WhiteNoise for static files. 'default' must be declared too, otherwise
# Django drops the file-system storage and every ImageField upload 500s.
STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage',
    },
}

# CORS — only the frontend (Vercel deploys + local dev) may call the API
# from a browser. Extra origins can be added via CORS_ALLOWED_ORIGINS env
# (comma-separated), e.g. a future custom domain.
# `\.?$` — browsers treat "web.app." (FQDN trailing dot) as a distinct
# origin; users do type it, and without this every API call CORS-fails.
CORS_ALLOWED_ORIGIN_REGEXES = [
    r'^https://arabswim.*\.vercel\.app\.?$',
    r'^https://arabswim.*\.web\.app\.?$',
    r'^https://arabswim.*\.firebaseapp\.com\.?$',
]
CORS_ALLOWED_ORIGINS = [
    o.strip() for o in os.environ.get('CORS_ALLOWED_ORIGINS', '').split(',') if o.strip()
] + [
    'http://localhost:5173',
    'http://127.0.0.1:5173',
    'http://localhost:3000',
]

# DRF — reads are public (rankings, results, profiles); every write
# (POST/PUT/PATCH/DELETE) requires an ADMIN-role user by default.
# Scoped exceptions (athlete self-edit, club portal) override per-viewset.
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
        'rest_framework.authentication.SessionAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'core.permissions.IsAdminOrReadOnly',
    ),
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 25,
    'DEFAULT_THROTTLE_CLASSES': [
        'rest_framework.throttling.AnonRateThrottle',
        'rest_framework.throttling.UserRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'anon': '200/minute',
        'user': '500/minute',
        # Tight scoped limits for credential endpoints (brute force / mass signup)
        'login': '10/minute',
        'register': '5/minute',
        'invite': '20/minute',
        'award_vote': '12/minute',
        'photo_request': '10/hour',
    },
    # CRITICAL: without this, DRF keys throttles on the whole X-Forwarded-For
    # header, so a scraper rotating that header gets a fresh bucket per request
    # and the limits above never apply. Railway puts exactly ONE proxy in front
    # of gunicorn, so trust one hop. BUMP TO 2 when Cloudflare is added in front.
    'NUM_PROXIES': 1,
}

# Uploads: cap request sizes (imports are the largest legitimate payloads)
DATA_UPLOAD_MAX_MEMORY_SIZE = 20 * 1024 * 1024  # 20 MB (non-file body; anti-DoS)
FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024  # 10 MB then temp file

# HTTPS hardening (production only; Railway terminates TLS at its proxy)
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30  # 30 days
    SECURE_HSTS_INCLUDE_SUBDOMAINS = False
    CSRF_TRUSTED_ORIGINS = ['https://*.railway.app']

# Email — use SMTP env vars when available (e.g. Gmail app password),
# otherwise fall back to console (for local dev / when no SMTP is set).
EMAIL_BACKEND = (
    'django.core.mail.backends.smtp.EmailBackend'
    if os.environ.get('EMAIL_HOST')
    else 'django.core.mail.backends.console.EmailBackend'
)
EMAIL_HOST = os.environ.get('EMAIL_HOST', 'smtp.gmail.com')
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'True') != 'False'
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', 'Arab Swim <noreply@arabswim.com>')
FRONTEND_URL = os.environ.get('FRONTEND_URL', 'https://arabswim-modernist.vercel.app')

# JWT
SIMPLE_JWT = {
    # Short access token limits the damage window of a stolen token. The
    # frontend auto-refreshes on 401 (api/client.js), so this is invisible.
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=30),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),
    # Rotate on refresh and blacklist the old one, so a leaked refresh token
    # stops working once the real user refreshes. Requires the token_blacklist
    # app (added to INSTALLED_APPS) + its migration (run on deploy via start.sh).
    # The frontend persists the rotated refresh token (api/client.js setTokens).
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
}
