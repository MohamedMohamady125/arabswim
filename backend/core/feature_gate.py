"""Feature-toggle API enforcement.

When an admin hides a site section with a launch toggle (``SiteFeature``,
Dashboard -> Site sections), the frontend removes it from the menus — but the
API behind it stays reachable by typing the URL or scripting it. This gate
closes that hole: a hidden section's API returns 404 to everyone who is not an
admin, so a hidden page truly cannot be read until the admin turns it back on.

Only page-level features that own a dedicated API URL prefix are gated here.
Features with no standalone prefix (``new_records`` is a filtered view of
``records``; ``live`` and ``compare`` ride shared endpoints) are left to the
frontend — gating their shared prefix would break the pages that are still
visible.

A missing ``SiteFeature`` row means the section is visible (same rule as the
rest of the site), so nothing is gated until an admin explicitly turns a
toggle off. Admins always pass (they preview hidden content before launch).
"""
from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse

# feature key -> the /api/v1/ path prefixes it owns. Longest match wins so a
# more specific prefix (market/images) is never shadowed by a shorter one.
FEATURE_PREFIXES = {
    'hall_of_fame': ('hall-of-fame/',),
    'coaches': ('coaches/',),
    'referees': ('referees/',),
    'news': ('news/',),
    'marketplace': ('market/',),
    'media': ('media/',),
    'records': ('records/',),
    'medals': ('medals/',),
    'rankings': ('rankings/',),
    'qualifying_times': ('qualifying-standards/',),
    'predictions': ('predictions/',),
    'calendar': ('calendar/',),
    'teams': ('teams/', 'trophies/', 'board-members/', 'training-sessions/'),
    'swimmers': ('swimmers/',),
    'academies': ('academies/',),
    'zones': ('zones/', 'zone-board-members/'),
    'lab': ('lab/',),
}

# (prefix, feature_key) sorted so the longest prefix is tested first.
_PREFIX_INDEX = sorted(
    ((p, key) for key, prefixes in FEATURE_PREFIXES.items() for p in prefixes),
    key=lambda pair: len(pair[0]), reverse=True,
)

_CACHE_KEY = 'core.feature_gate.disabled'
_API_ROOT = '/api/v1/'


def _enforced():
    """Off inside the test runner unless a test opts in with FEATURE_GATE_ENFORCED
    (every ordinary test hits the API anonymously)."""
    forced = getattr(settings, 'FEATURE_GATE_ENFORCED', None)
    import sys
    return forced if forced is not None else 'test' not in sys.argv


def disabled_features():
    """Set of feature keys an admin has turned OFF. Cached ~20s (same TTL as
    the pre-launch lock) so the common request path skips the DB."""
    val = cache.get(_CACHE_KEY)
    if val is None:
        from .models import SiteFeature
        val = set(SiteFeature.objects.filter(enabled=False)
                  .values_list('key', flat=True))
        cache.set(_CACHE_KEY, val, 20)
    return val


def forget_cached_state():
    cache.delete(_CACHE_KEY)


def _feature_for_path(path):
    """The gated feature key owning this request path, or None."""
    if not path.startswith(_API_ROOT):
        return None
    rest = path[len(_API_ROOT):]
    for prefix, key in _PREFIX_INDEX:
        if rest.startswith(prefix):
            return key
    return None


# A signed-in owner keeps using the API of their OWN section even while the
# admin hides it from the public: their page must not go dark on them.
_OWNER_ROLES = {
    'teams': ('CLUB', 'FEDERATION'),
    'academies': ('ACADEMY',),
    'swimmers': ('ATHLETE',),
    'coaches': ('COACH',),
    'referees': ('REFEREE',),
}


def _request_user(request):
    user = getattr(request, 'user', None)
    if user is not None and user.is_authenticated:
        return user  # Django admin session
    try:
        from rest_framework_simplejwt.authentication import JWTAuthentication
        auth = JWTAuthentication().authenticate(request)
        return auth[0] if auth is not None else None
    except Exception:
        return None


def _may_pass(request, key):
    user = _request_user(request)
    if user is None:
        return False
    from .permissions import is_admin
    if is_admin(user):
        return True
    return getattr(user, 'role', None) in _OWNER_ROLES.get(key, ())


class FeatureGateMiddleware:
    """404 a hidden section's API for non-admins. Runs after the pre-launch
    lock (so an anonymous visitor is already blocked before launch); this
    matters once the site is public and the admin hides a single section."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (request.method != 'OPTIONS' and _enforced()):
            key = _feature_for_path(request.path)
            if key and key in disabled_features() and not _may_pass(request, key):
                return JsonResponse({'detail': 'Not found.'}, status=404)
        return self.get_response(request)
