import re

from rest_framework import viewsets, permissions
from rest_framework.decorators import api_view, permission_classes, action, throttle_classes
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.response import Response
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.utils.crypto import get_random_string
from django.core.mail import send_mail
from django.conf import settings as django_settings
from django.apps import apps
from .models import Country, Event, ProfileClaim, PhotoRequest, SiteFeature, ChangeLog
from .permissions import IsAdmin, is_admin
from .serializers import (
    UserSerializer, CountrySerializer, EventSerializer,
    RegisterSerializer, ProfileClaimSerializer, ChangeLogSerializer,
)

User = get_user_model()


class RegisterRateThrottle(AnonRateThrottle):
    """Per-IP cap on self-registration (rate from settings: 'register')."""
    scope = 'register'


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def me(request):
    return Response(UserSerializer(request.user).data)


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@throttle_classes([RegisterRateThrottle])
def register(request):
    serializer = RegisterSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    user = serializer.save()
    from rest_framework_simplejwt.tokens import RefreshToken
    refresh = RefreshToken.for_user(user)
    return Response({
        'user': UserSerializer(user).data,
        'access': str(refresh.access_token),
        'refresh': str(refresh),
    }, status=201)


@api_view(['POST'])
@permission_classes([IsAdmin])
def create_org_account(request):
    """Admin creates a CLUB, ACADEMY or FEDERATION account for an org's
    email. The generated password is returned exactly once."""
    kind = str(request.data.get('kind', '')).upper()
    email = str(request.data.get('email', '')).strip().lower()
    if kind not in ('CLUB', 'ACADEMY', 'FEDERATION'):
        return Response({'error': 'kind must be CLUB, ACADEMY or FEDERATION'}, status=400)
    if not email or '@' not in email:
        return Response({'error': 'A valid email is required'}, status=400)
    if User.objects.filter(email__iexact=email).exists():
        return Response({'error': 'An account with this email already exists'}, status=400)

    team = country = academy = None
    if kind == 'CLUB':
        from teams.models import Team
        team = Team.objects.filter(pk=request.data.get('team')).first()
        if not team:
            return Response({'error': 'A valid team is required for a club account'}, status=400)
        if team.accounts.exists():
            return Response({'error': 'This club already has an account'}, status=400)
    elif kind == 'ACADEMY':
        from academies.models import Academy
        academy = Academy.objects.filter(pk=request.data.get('academy')).first()
        if not academy:
            return Response({'error': 'A valid academy is required for an academy account'}, status=400)
        if academy.accounts.exists():
            return Response({'error': 'This academy already has an account'}, status=400)
    else:
        country = Country.objects.filter(pk=request.data.get('country')).first()
        if not country:
            return Response({'error': 'A valid country is required for a federation account'}, status=400)
        if country.federation_accounts.exists():
            return Response({'error': 'This federation already has an account'}, status=400)

    base = email.split('@')[0][:24] or kind.lower()
    username = base
    suffix = 1
    while User.objects.filter(username=username).exists():
        suffix += 1
        username = f'{base}{suffix}'

    password = get_random_string(14)
    user = User.objects.create_user(
        username=username, email=email, password=password,
        role=kind, team=team, country=country, academy=academy,
    )
    data = UserSerializer(user).data
    data['password'] = password
    return Response(data, status=201)


# Top-level site sections (kept for GET defaults so the frontend always sees them)
FEATURE_KEYS = [
    'hall_of_fame', 'coaches', 'news', 'marketplace', 'media',
    'records', 'new_records', 'medals', 'rankings', 'qualifying_times',
    'predictions', 'calendar', 'live', 'compare', 'teams', 'swimmers',
    'academies', 'zones',
]

# Subfeature keys use dot notation, e.g. 'fed.tab.board', 'club.tab.training',
# 'swimmer.tab.gallery'. Any well-formed key is accepted; the frontend registry
# (src/featureRegistry.js) is the source of truth for what exists.
_FEATURE_KEY_RE = re.compile(r'^[a-z0-9_]+(\.[a-z0-9_]+)*$')


@api_view(['GET', 'PATCH'])
@permission_classes([permissions.AllowAny])
def site_features(request):
    """GET: public map of visibility toggles (missing key = visible).
    PATCH (admin): update any number of toggles, {key: bool}."""
    if request.method == 'PATCH':
        if not is_admin(request.user):
            return Response({'error': 'Admin only'}, status=403)
        for key, val in request.data.items():
            if isinstance(key, str) and len(key) <= 40 and _FEATURE_KEY_RE.match(key):
                SiteFeature.objects.update_or_create(
                    key=key, defaults={'enabled': bool(val)}
                )
        from .prelaunch import forget_cached_state
        forget_cached_state()
        from .feature_gate import forget_cached_state as forget_feature_state
        forget_feature_state()
    out = {key: True for key in FEATURE_KEYS}
    # the pre-launch lock is on until an admin turns it off (core/prelaunch.py)
    out['prelaunch'] = True
    out.update(dict(SiteFeature.objects.values_list('key', 'enabled')))
    return Response(out)


class ProfileClaimViewSet(viewsets.ModelViewSet):
    queryset = ProfileClaim.objects.select_related('user', 'swimmer')
    serializer_class = ProfileClaimSerializer
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    http_method_names = ['get', 'post', 'head', 'options']

    def get_permissions(self):
        if self.action in ('create', 'mine'):
            return [permissions.IsAuthenticated()]
        return [IsAdmin()]

    def get_queryset(self):
        qs = super().get_queryset()
        status_param = self.request.query_params.get('status')
        if status_param:
            qs = qs.filter(status=status_param.upper())
        return qs

    def create(self, request, *args, **kwargs):
        user = request.user
        if user.swimmer_id:
            return Response({'error': 'Your account is already linked to a swimmer profile'}, status=400)
        if user.claims.filter(status='PENDING').exists():
            return Response({'error': 'You already have a claim pending review'}, status=400)
        # Resubmit: a declined claim on the same swimmer can be retried
        if user.claims.filter(status='APPROVED').exists():
            return Response({'error': 'You already have an approved claim'}, status=400)

        from swimmers.models import Swimmer
        swimmer = Swimmer.objects.filter(pk=request.data.get('swimmer')).first()
        if not swimmer or swimmer.is_relay_team:
            return Response({'error': 'A valid swimmer is required'}, status=400)
        if hasattr(swimmer, 'account') and swimmer.account:
            return Response({'error': 'This swimmer profile has already been claimed'}, status=400)

        document = request.FILES.get('id_document')
        from core.uploads import validate_image
        err = validate_image(document)
        if err:
            return Response({'error': err}, status=400)

        claim = ProfileClaim.objects.create(user=user, swimmer=swimmer, id_document=document)
        return Response(ProfileClaimSerializer(claim, context={'request': request}).data, status=201)

    @action(detail=False, methods=['get'])
    def mine(self, request):
        claims = self.get_queryset().filter(user=request.user)
        return Response(ProfileClaimSerializer(claims, many=True, context={'request': request}).data)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        from django.db import transaction
        claim = self.get_object()
        if claim.status != 'PENDING':
            return Response({'error': 'This claim has already been reviewed'}, status=400)
        if hasattr(claim.swimmer, 'account') and claim.swimmer.account:
            return Response({'error': 'This swimmer profile has already been claimed'}, status=400)
        # Approving overwrites the account's role with ATHLETE. Refuse if the
        # account is already something else (CLUB/FEDERATION/ACADEMY/ADMIN) —
        # a swimmer claim must never silently demote a club or federation
        # owner. Only a plain viewer (or an existing athlete) may become one.
        if claim.user.role not in ('VIEWER', 'ATHLETE'):
            return Response(
                {'error': f'This account is a {claim.user.get_role_display()} and cannot be '
                          f'converted to an athlete profile. Ask the user to sign up a separate account.'},
                status=400)
        with transaction.atomic():
            claim.user.role = 'ATHLETE'
            claim.user.swimmer = claim.swimmer
            claim.user.save(update_fields=['role', 'swimmer'])
            claim.status = 'APPROVED'
            claim.reviewed_at = timezone.now()
            claim.reviewed_by = request.user
            claim.save(update_fields=['status', 'reviewed_at', 'reviewed_by'])
            # Auto-decline other pending claims on the same swimmer
            ProfileClaim.objects.filter(swimmer=claim.swimmer, status='PENDING').exclude(pk=claim.pk).update(
                status='DECLINED', note='Profile was claimed by another verified account',
                reviewed_at=timezone.now(), reviewed_by=request.user,
            )
        _send_claim_email(claim, approved=True)
        return Response(ProfileClaimSerializer(claim, context={'request': request}).data)

    @action(detail=True, methods=['post'])
    def decline(self, request, pk=None):
        claim = self.get_object()
        if claim.status != 'PENDING':
            return Response({'error': 'This claim has already been reviewed'}, status=400)
        claim.status = 'DECLINED'
        claim.note = str(request.data.get('note', '') or '')
        claim.reviewed_at = timezone.now()
        claim.reviewed_by = request.user
        claim.save(update_fields=['status', 'note', 'reviewed_at', 'reviewed_by'])
        _send_claim_email(claim, approved=False)
        return Response(ProfileClaimSerializer(claim, context={'request': request}).data)


def _send_claim_email(claim, approved):
    """Send an email notification when a profile claim is approved or declined."""
    import logging
    logger = logging.getLogger(__name__)
    email = claim.user.email
    if not email:
        return
    swimmer_name = claim.swimmer.name
    base = django_settings.FRONTEND_URL
    profile_url = f'{base}/swimmers/{claim.swimmer_id}'
    if approved:
        subject = f'Your profile claim for {swimmer_name} has been approved'
        body = (
            f'Hi {claim.user.first_name or claim.user.username},\n\n'
            f'Your claim on the swimmer profile "{swimmer_name}" has been approved. '
            f'Your account is now verified as an athlete on Arab Swim.\n\n'
            f'You can view and edit your profile at:\n'
            f'{profile_url}\n\n'
            f'— Arab Swim'
        )
    else:
        subject = f'Your profile claim for {swimmer_name} was declined'
        reason = claim.note or 'No specific reason provided.'
        body = (
            f'Hi {claim.user.first_name or claim.user.username},\n\n'
            f'Your claim on the swimmer profile "{swimmer_name}" was declined.\n\n'
            f'Reason: {reason}\n\n'
            f'You can submit a new claim with a clearer ID document at:\n'
            f'{profile_url}\n\n'
            f'— Arab Swim'
        )
    try:
        send_mail(subject, body, django_settings.DEFAULT_FROM_EMAIL, [email])
        logger.info('Claim %s email sent to %s (claim #%s)', 'approval' if approved else 'decline', email, claim.pk)
    except Exception:
        logger.warning('Failed to send claim email to %s (claim #%s)', email, claim.pk, exc_info=True)


class _PhotoRequestThrottle(UserRateThrottle):
    """Each request can store a 15 MB file: cap how fast one account can
    fill the volume (rate from settings: 'photo_request')."""
    scope = 'photo_request'


class PhotoRequestViewSet(viewsets.ModelViewSet):
    """Athletes submit profile photo changes; admin approves/rejects in bulk."""
    queryset = PhotoRequest.objects.select_related('swimmer', 'user')
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    http_method_names = ['get', 'post', 'head', 'options']

    def get_throttles(self):
        if self.action == 'create':
            return [_PhotoRequestThrottle()]
        return super().get_throttles()

    def get_permissions(self):
        if self.action in ('create',):
            return [permissions.IsAuthenticated()]
        return [IsAdmin()]

    def get_queryset(self):
        qs = super().get_queryset()
        status_param = self.request.query_params.get('status')
        if status_param:
            qs = qs.filter(status=status_param.upper())
        return qs

    def create(self, request, *args, **kwargs):
        user = request.user
        if not user.swimmer_id:
            return Response({'error': 'You must claim a profile first'}, status=400)
        photo = request.FILES.get('photo')
        if not photo:
            return Response({'error': 'No photo provided'}, status=400)
        from core.uploads import validate_image
        err = validate_image(photo)
        if err:
            return Response({'error': err}, status=400)
        # Cancel any existing pending request
        PhotoRequest.objects.filter(swimmer_id=user.swimmer_id, status='PENDING').update(status='DECLINED')
        pr = PhotoRequest.objects.create(swimmer_id=user.swimmer_id, user=user, photo=photo)
        return Response({
            'id': pr.id, 'status': 'PENDING',
            'message': 'Photo submitted for review — you will be notified when it is approved.',
        }, status=201)

    def list(self, request):
        qs = self.filter_queryset(self.get_queryset())
        data = []
        for pr in qs:
            data.append({
                'id': pr.id,
                'swimmer_id': pr.swimmer_id,
                'swimmer_name': pr.swimmer.name,
                'user_email': pr.user.email,
                'photo': pr.photo.url if pr.photo else '',
                'status': pr.status,
                'created_at': pr.created_at.isoformat(),
            })
        return Response(data)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        pr = self.get_object()
        if pr.status != 'PENDING':
            return Response({'error': 'Already reviewed'}, status=400)
        pr.status = 'APPROVED'
        pr.reviewed_at = timezone.now()
        pr.save(update_fields=['status', 'reviewed_at'])
        # Apply the photo to the swimmer profile
        from swimmers.models import Swimmer
        swimmer = pr.swimmer
        swimmer.photo = pr.photo
        swimmer.save(update_fields=['photo'])
        return Response({'status': 'approved', 'swimmer_name': swimmer.name})

    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        pr = self.get_object()
        if pr.status != 'PENDING':
            return Response({'error': 'Already reviewed'}, status=400)
        pr.status = 'DECLINED'
        pr.reviewed_at = timezone.now()
        pr.save(update_fields=['status', 'reviewed_at'])
        # Email the athlete
        email = pr.user.email
        if email:
            base = django_settings.FRONTEND_URL
            try:
                send_mail(
                    f'Photo update declined for {pr.swimmer.name}',
                    f'Hi {pr.user.first_name or pr.user.username},\n\n'
                    f'Your photo update for "{pr.swimmer.name}" was declined. '
                    f'Please upload a clear, appropriate photo.\n\n'
                    f'You can try again at: {base}/swimmers/{pr.swimmer_id}\n\n'
                    f'— Arab Swim',
                    django_settings.DEFAULT_FROM_EMAIL, [email])
            except Exception:
                pass
        return Response({'status': 'declined'})

    @action(detail=False, methods=['post'], url_path='bulk-approve')
    def bulk_approve(self, request):
        ids = request.data.get('ids', [])
        if not ids:
            return Response({'error': 'No ids provided'}, status=400)
        from swimmers.models import Swimmer
        approved = 0
        for pr in PhotoRequest.objects.filter(id__in=ids, status='PENDING').select_related('swimmer'):
            pr.status = 'APPROVED'
            pr.reviewed_at = timezone.now()
            pr.save(update_fields=['status', 'reviewed_at'])
            pr.swimmer.photo = pr.photo
            pr.swimmer.save(update_fields=['photo'])
            approved += 1
        return Response({'approved': approved})

    @action(detail=False, methods=['post'], url_path='bulk-reject')
    def bulk_reject(self, request):
        ids = request.data.get('ids', [])
        if not ids:
            return Response({'error': 'No ids provided'}, status=400)
        rejected = 0
        for pr in PhotoRequest.objects.filter(id__in=ids, status='PENDING').select_related('swimmer', 'user'):
            pr.status = 'DECLINED'
            pr.reviewed_at = timezone.now()
            pr.save(update_fields=['status', 'reviewed_at'])
            rejected += 1
        return Response({'rejected': rejected})


@api_view(['GET'])
def fina_points_preview(request):
    """Preview World Aquatics points for a time/event/gender/pool combo."""
    from importer.points import calculate_points
    try:
        time_cs = int(request.query_params.get('time_cs', 0))
        event_id = int(request.query_params.get('event', 0))
    except (TypeError, ValueError):
        return Response({'points': 0})
    gender = request.query_params.get('gender', 'M')
    pool = request.query_params.get('pool', 'LCM')
    event = Event.objects.filter(id=event_id).first()
    if not event or time_cs <= 0:
        return Response({'points': 0})
    return Response({'points': calculate_points(time_cs, event.name, gender, pool)})


def _fmt_cs(cs):
    minutes = cs // 6000
    seconds = (cs % 6000) // 100
    centis = cs % 100
    if minutes:
        return f'{minutes}:{seconds:02d}.{centis:02d}'
    return f'{seconds}.{centis:02d}'


class CountryViewSet(viewsets.ModelViewSet):
    queryset = Country.objects.all()
    serializer_class = CountrySerializer
    pagination_class = None

    def get_permissions(self):
        if self.action == 'partial_update':
            from .permissions import CanManageOwnFederation
            return [CanManageOwnFederation()]
        if self.action == 'ensure_national_team':
            return [permissions.IsAuthenticated()]
        return super().get_permissions()

    def partial_update(self, request, *args, **kwargs):
        # a federation account edits its contact card and social links only
        if not is_admin(request.user):
            bad = [k for k in request.data.keys() if not k.startswith('federation_')]
            if bad:
                return Response({'error': 'You can edit your federation contact details and social links only.'},
                                status=400)
        return super().partial_update(request, *args, **kwargs)

    @action(detail=True, methods=['post'], url_path='ensure-national-team')
    def ensure_national_team(self, request, pk=None):
        """The federation's board, coaches and news hang off its national
        team row. Return it, creating it when the country has none yet."""
        from teams.models import Team
        country = self.get_object()
        if not (is_admin(request.user)
                or (request.user.role == 'FEDERATION' and request.user.country_id == country.id)):
            return Response({'error': 'Not allowed'}, status=403)
        team = Team.objects.filter(country=country, is_national_team=True).order_by('id').first()
        if team is None:
            name = f'{country.name} National Team'
            n = 1
            while Team.objects.filter(name__iexact=name).exists():
                n += 1
                name = f'{country.name} National Team {n}'
            team = Team.objects.create(name=name, country=country, is_national_team=True)
        return Response({'id': team.id, 'name': team.name})

    def get_queryset(self):
        qs = super().get_queryset()
        # ?has_swimmers=true → only countries with at least one real swimmer,
        # so filter dropdowns list the ~dozen nations we actually have data
        # for instead of all ~200 world nations.
        if self.request.query_params.get('has_swimmers') == 'true':
            qs = qs.filter(swimmers__is_relay_team=False).distinct()
        # Arab nations (incl. GCC) always lead every nationality list/dropdown,
        # each block alphabetical.
        from django.db.models import Case, When, Value, IntegerField
        return qs.order_by(
            Case(When(region__in=('ARAB', 'GCC'), then=Value(0)),
                 default=Value(1), output_field=IntegerField()),
            'name')

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        if request.query_params.get('with_stats'):
            from django.db.models import Count, Q, Exists, OuterRef
            from medals.models import Medal
            counts = dict(
                Country.objects.annotate(
                    n=Count('swimmers', filter=Q(swimmers__is_relay_team=False))
                ).values_list('id', 'n')
            )
            club_counts = dict(
                Country.objects.annotate(n=Count('teams')).values_list('id', 'n')
            )
            # Medals won by each nation's swimmers at Arab & GCC championships
            # (relay podiums counted once via the relay-team placeholder row)
            placeholder = Medal.objects.filter(
                result=OuterRef('result'), swimmer__is_relay_team=True)
            medal_rows = (
                Medal.objects
                .filter(championship__classification__name__in=['Arab', 'GCC'])
                .exclude(Q(swimmer__is_relay_team=False) & Q(Exists(placeholder)))
                .values('swimmer__nationality_id')
                .annotate(
                    gold=Count('id', filter=Q(medal_type='GOLD')),
                    silver=Count('id', filter=Q(medal_type='SILVER')),
                    bronze=Count('id', filter=Q(medal_type='BRONZE')),
                )
            )
            medals = {m['swimmer__nationality_id']: m for m in medal_rows}
            for row in response.data:
                row['swimmers_count'] = counts.get(row['id'], 0)
                row['clubs_count'] = club_counts.get(row['id'], 0)
                m = medals.get(row['id'])
                row['gold'] = m['gold'] if m else 0
                row['silver'] = m['silver'] if m else 0
                row['bronze'] = m['bronze'] if m else 0
        return response

    @action(detail=True, methods=['get'])
    def profile(self, request, pk=None):
        """Everything we know about one country, aggregated for its profile page."""
        from django.db.models import Count, Q, Min
        from championships.models import Result
        from medals.models import Medal
        from records.models import Record

        from swimmers.models import Swimmer as _Swimmer
        from championships.models import Championship as _Championship
        from teams.models import Team as _Team

        # pk='arab' → the virtual pan-Arab federation: every ARAB+GCC nation
        # aggregated into one profile (no Country row exists for it).
        is_arab_fed = (pk == 'arab')
        _R = ['ARAB', 'GCC']
        if is_arab_fed:
            country = None
            swimmers_base = _Swimmer.objects.filter(nationality__region__in=_R)
            hosted_qs = _Championship.objects.filter(country__region__in=_R)
            teams_count = _Team.objects.filter(country__region__in=_R).count()
            # Board/team storage for the virtual federation: the dedicated
            # countryless national team created by the teams data migration.
            own_teams_qs = _Team.objects.filter(country__isnull=True, is_national_team=True)
        else:
            country = self.get_object()
            swimmers_base = country.swimmers
            hosted_qs = country.championships
            teams_count = country.teams.count()
            own_teams_qs = country.teams.all()

        swimmer_counts = swimmers_base.filter(is_relay_team=False).aggregate(
            total=Count('id'), male=Count('id', filter=Q(sex='M')),
            female=Count('id', filter=Q(sex='F')),
        )
        # STRICT country attribution: a swim/medal/record belongs to the
        # country the athlete REPRESENTED at that meet (Result/Medal/Record
        # stamps), never the swimmer's current nationality — otherwise a
        # nationality change drags their whole history to the new country.
        # Unstamped legacy rows fall back to the swimmer's nationality.
        if is_arab_fed:
            results_qs = Result.objects.filter(
                Q(nationality__region__in=_R)
                | Q(nationality__isnull=True, swimmer__nationality__region__in=_R))
            medals_qs = Medal.objects.filter(
                Q(nationality__region__in=_R)
                | Q(nationality__isnull=True, swimmer__nationality__region__in=_R))
        else:
            results_qs = Result.objects.filter(
                Q(nationality=country)
                | Q(nationality__isnull=True, swimmer__nationality=country))
            medals_qs = Medal.objects.filter(
                Q(nationality=country)
                | Q(nationality__isnull=True, swimmer__nationality=country))
        medal_counts = medals_qs.aggregate(
            gold=Count('id', filter=Q(medal_type='GOLD')),
            silver=Count('id', filter=Q(medal_type='SILVER')),
            bronze=Count('id', filter=Q(medal_type='BRONZE')),
            total=Count('id'),
        )
        if is_arab_fed:
            # The pan-Arab page shows the REGIONAL record books (Arab, GCC,
            # continental, world…) — 22 national record sets would flood it.
            records_qs = Record.objects.exclude(record_type='NATIONAL')
        else:
            records_qs = Record.objects.filter(
                Q(country=country)
                | Q(country__isnull=True, swimmer__nationality=country))

        # Medal tally per championship classification (Arab, National, ...)
        medals_by_classification = [
            {'name': m['championship__classification__name'] or 'Other',
             'gold': m['gold'], 'silver': m['silver'],
             'bronze': m['bronze'], 'total': m['total']}
            for m in (medals_qs.values('championship__classification__name')
                      .annotate(gold=Count('id', filter=Q(medal_type='GOLD')),
                                silver=Count('id', filter=Q(medal_type='SILVER')),
                                bronze=Count('id', filter=Q(medal_type='BRONZE')),
                                total=Count('id'))
                      .order_by('-total'))
        ]

        # Country battle: swimmers per country in the top-100 Arab ranking
        # (best single-swim FINA points, individual swimmers, Arab+GCC region)
        from django.db.models import Max
        from swimmers.models import Swimmer
        top100 = list(
            Result.objects.filter(
                fina_points__isnull=False, swimmer__is_relay_team=False,
                is_hc=False, time_centiseconds__gt=0,
                swimmer__nationality__region__in=['ARAB', 'GCC'])
            .values('swimmer_id')
            .annotate(best=Max('fina_points'))
            .order_by('-best')[:100]
        )
        battle_counts = {}
        for s in Swimmer.objects.filter(
                id__in=[r['swimmer_id'] for r in top100]).select_related('nationality'):
            if not s.nationality_id:
                continue
            key = s.nationality_id
            if key not in battle_counts:
                battle_counts[key] = {
                    'country_id': s.nationality_id,
                    'name': s.nationality.name,
                    'code': s.nationality.code,
                    'flag_url': s.nationality.flag_url,
                    'count': 0,
                }
            battle_counts[key]['count'] += 1
        country_battle = sorted(
            battle_counts.values(), key=lambda x: (-x['count'], x['name']))

        stats = {
            'swimmers': swimmer_counts['total'],
            'swimmers_male': swimmer_counts['male'],
            'swimmers_female': swimmer_counts['female'],
            'results': results_qs.count(),
            'championships_hosted': hosted_qs.count(),
            'teams': teams_count,
            'records': records_qs.count(),
            'medals': medal_counts['total'],
            # International-level metrics (National-classified meets excluded)
            'arab_records': records_qs.filter(record_type='ARAB').count(),
            'intl_swimmers': (
                results_qs.filter(swimmer__is_relay_team=False)
                .exclude(championship__classification__name='National')
                .values('swimmer_id').distinct().count()
            ),
        }

        # Demographics for the Statistics pies: age buckets and stroke mix
        from datetime import date as _date
        cur_year = _date.today().year
        birth_years = list(
            swimmers_base.filter(is_relay_team=False)
            .filter(Q(date_of_birth__isnull=False) | Q(birth_year__isnull=False))
            .values_list('date_of_birth__year', 'birth_year'))
        age_buckets = {'U12': 0, '12-14': 0, '15-17': 0, '18-20': 0, '21-24': 0, '25+': 0}
        for dob_year, by in birth_years:
            y = dob_year or by
            age = cur_year - y
            if age < 12:
                age_buckets['U12'] += 1
            elif age <= 14:
                age_buckets['12-14'] += 1
            elif age <= 17:
                age_buckets['15-17'] += 1
            elif age <= 20:
                age_buckets['18-20'] += 1
            elif age <= 24:
                age_buckets['21-24'] += 1
            else:
                age_buckets['25+'] += 1
        stroke_rows = (results_qs.filter(swimmer__is_relay_team=False,
                                         event__is_relay=False)
                       .exclude(event__stroke='')
                       .values('event__stroke').annotate(n=Count('id'))
                       .order_by('-n'))
        demographics = {
            'ages': [{'label': k, 'count': v} for k, v in age_buckets.items() if v > 0],
            'strokes': [{'label': r['event__stroke'], 'count': r['n']} for r in stroke_rows],
        }

        # Top swimmers by best FINA (best single swim each)
        top_swimmers = []
        seen = set()
        fina_qs = (results_qs.filter(fina_points__isnull=False, swimmer__is_relay_team=False,
                                     is_hc=False, time_centiseconds__gt=0)
                   .select_related('swimmer', 'event', 'championship')
                   .order_by('-fina_points'))
        sex_counts = {'M': 0, 'F': 0}
        for r in fina_qs[:2000]:
            if r.swimmer_id in seen:
                continue
            sex = r.swimmer.sex
            if sex_counts.get(sex, 6) >= 6:
                continue
            seen.add(r.swimmer_id)
            sex_counts[sex] = sex_counts.get(sex, 0) + 1
            top_swimmers.append({
                'id': r.swimmer_id, 'name': r.swimmer.name, 'sex': sex,
                'photo': r.swimmer.photo.url if r.swimmer.photo else None,
                'club': r.swimmer.club, 'best_fina': r.fina_points,
                'best_event': r.event.name, 'best_time': _fmt_cs(r.time_centiseconds),
                'championship': r.championship.name,
            })
            if len(top_swimmers) >= 12:
                break
        top_swimmers.sort(key=lambda s: (-(s['best_fina'] or 0), s['name'] or ''))

        # Best Season Performance: the top FINA swim of the CURRENT season
        # (calendar year), never an all-time swim from years back. If the
        # current year has no results yet, fall back to the most recent
        # year that does — same convention as the swimmer profile stats.
        season_year = cur_year
        if not fina_qs.filter(championship__date__year=season_year).exists():
            latest_date = (fina_qs.order_by('-championship__date')
                           .values_list('championship__date', flat=True).first())
            if latest_date:
                season_year = latest_date.year
        sb = (fina_qs.filter(championship__date__year=season_year)
              .order_by('-fina_points').first())
        season_best = None
        if sb:
            season_best = {
                'id': sb.swimmer_id, 'name': sb.swimmer.name, 'sex': sb.swimmer.sex,
                'photo': sb.swimmer.photo.url if sb.swimmer.photo else None,
                'best_fina': sb.fina_points, 'best_event': sb.event.name,
                'best_time': _fmt_cs(sb.time_centiseconds),
                'championship': sb.championship.name,
                'season': season_year,
            }

        # National best time per event / sex / pool (individual events)
        groups = (results_qs.filter(event__is_relay=False, time_centiseconds__gt=0,
                                    is_hc=False)
                  .values('event_id', 'swimmer__sex', 'championship__pool')
                  .annotate(best=Min('time_centiseconds')))
        best_lookup = {(g['event_id'], g['swimmer__sex'], g['championship__pool']): g['best']
                       for g in groups}
        best_times = []
        if best_lookup:
            filt = Q()
            for (event_id, sex, pool), cs in best_lookup.items():
                filt |= Q(event_id=event_id, swimmer__sex=sex,
                          championship__pool=pool, time_centiseconds=cs)
            best_rows = (results_qs.filter(filt)
                         .select_related('event', 'swimmer', 'championship')
                         .order_by('event__sort_order', 'event__distance'))
            emitted = set()
            for r in best_rows:
                key = (r.event_id, r.swimmer.sex, r.championship.pool)
                if key in emitted:
                    continue
                emitted.add(key)
                best_times.append({
                    'event': r.event.name, 'sex': r.swimmer.sex,
                    'pool': r.championship.pool,
                    'time': _fmt_cs(r.time_centiseconds),
                    'fina': r.fina_points,
                    'swimmer_id': r.swimmer_id, 'swimmer': r.swimmer.name,
                    'age_at_competition': r.age_at_competition,
                    'championship': r.championship.name,
                    'date': r.championship.date,
                })

        # Only CURRENT records: the DB keeps progression history, so pick the
        # fastest row per scope group. For regional scopes (ARAB/GCC/...) the
        # group minimum is computed globally — a beaten Arab record still held
        # in this country's history must not display as current.
        rec_rows = list(records_qs.select_related('event', 'swimmer')
                        .order_by('event__sort_order', 'event__distance'))
        regional_types = {rec.record_type for rec in rec_rows
                          if rec.record_type != 'NATIONAL'}
        global_min = {}
        if regional_types:
            for g in (Record.objects.filter(record_type__in=regional_types)
                      .values('record_type', 'event_id', 'swimmer__sex',
                              'pool', 'age_category')
                      .annotate(best=Min('time_centiseconds'))):
                global_min[(g['record_type'], g['event_id'], g['swimmer__sex'],
                            g['pool'], g['age_category'])] = g['best']
        national_min = {}
        for rec in rec_rows:
            if rec.record_type != 'NATIONAL':
                continue
            k = (rec.event_id, rec.swimmer.sex, rec.pool, rec.age_category)
            if k not in national_min or rec.time_centiseconds < national_min[k]:
                national_min[k] = rec.time_centiseconds
        best_row = {}   # group key -> record (ties: earliest date wins)
        for rec in rec_rows:
            key = (rec.record_type, rec.event_id, rec.swimmer.sex,
                   rec.pool, rec.age_category)
            if rec.record_type == 'NATIONAL':
                best = national_min[(rec.event_id, rec.swimmer.sex,
                                     rec.pool, rec.age_category)]
            else:
                best = global_min.get(key, rec.time_centiseconds)
            if rec.time_centiseconds != best:
                continue
            held = best_row.get(key)
            if held is None or rec.result_date < held.result_date:
                best_row[key] = rec
        kept = set(best_row.values())
        current = [rec for rec in rec_rows if rec in kept]

        records = [{
            'id': rec.id, 'record_type': rec.record_type, 'event': rec.event.name,
            'swimmer_id': rec.swimmer_id, 'swimmer': rec.swimmer.name,
            'swimmer_photo': rec.swimmer.photo.url if rec.swimmer.photo else None,
            'sex': rec.swimmer.sex, 'time': _fmt_cs(rec.time_centiseconds),
            'pool': rec.pool, 'age_category': rec.age_category,
            'location': rec.location, 'meet_name': rec.meet_name,
            'date': rec.result_date, 'is_new': rec.is_new,
        } for rec in current]

        from django.conf import settings as _settings

        def _medalist_list(qs, limit=20):
            rows = list(
                qs.filter(swimmer__is_relay_team=False)
                .values('swimmer_id', 'swimmer__name', 'swimmer__sex', 'swimmer__photo')
                .annotate(gold=Count('id', filter=Q(medal_type='GOLD')),
                          silver=Count('id', filter=Q(medal_type='SILVER')),
                          bronze=Count('id', filter=Q(medal_type='BRONZE')),
                          total=Count('id'))
                .order_by('-gold', '-silver', '-bronze', 'swimmer__name')[:limit]
            )
            for m in rows:
                m['id'] = m.pop('swimmer_id')
                m['name'] = m.pop('swimmer__name')
                m['sex'] = m.pop('swimmer__sex')
                _photo = m.pop('swimmer__photo')
                m['photo'] = (_settings.MEDIA_URL + _photo) if _photo else None
            return rows

        top_medalists = _medalist_list(medals_qs)
        _national_q = Q(championship__classification__name__iexact='national')
        top_medalists_international = _medalist_list(
            medals_qs.exclude(_national_q)
            .exclude(championship__classification__name__iexact='other')
            .exclude(championship__classification__isnull=True))
        top_medalists_national = _medalist_list(medals_qs.filter(_national_q))

        championships_hosted = [{
            'id': c.id, 'name': c.name, 'date': c.date, 'pool': c.pool,
            'location': c.location,
            'classification': c.classification.name if c.classification else None,
        } for c in hosted_qs.select_related('classification').all()[:300]]

        # Championships participated: every championship where this country has results
        from championships.models import Championship
        participated_ids = (results_qs.values_list('championship_id', flat=True)
                            .distinct())
        participated_champs = (Championship.objects
                               .filter(id__in=participated_ids)
                               .select_related('country', 'classification')
                               .order_by('-date'))
        championships_participated = []
        # ?lite=1 → counts only, no per-championship athlete lists. Three
        # grouped queries instead of three per championship; the pan-Arab
        # profile drops from ~2.6 MB to a few KB here. Default (no param)
        # keeps the full payload for clients that list the athletes.
        lite = bool(request.query_params.get('lite'))
        if lite:
            res_by_champ = {
                r['championship_id']: r for r in results_qs.values('championship_id').annotate(
                    n=Count('id'),
                    sw=Count('swimmer_id', filter=Q(swimmer__is_relay_team=False), distinct=True),
                )
            }
            med_by_champ = {
                m['championship_id']: m for m in medals_qs.values('championship_id').annotate(
                    gold=Count('id', filter=Q(medal_type='GOLD')),
                    silver=Count('id', filter=Q(medal_type='SILVER')),
                    bronze=Count('id', filter=Q(medal_type='BRONZE')),
                    total=Count('id'),
                )
            }
            for c in participated_champs:
                r = res_by_champ.get(c.id, {})
                m = med_by_champ.get(c.id, {})
                championships_participated.append({
                    'id': c.id, 'name': c.name, 'date': c.date, 'pool': c.pool,
                    'location': c.location,
                    'classification': c.classification.name if c.classification else None,
                    'results_count': r.get('n', 0),
                    'swimmers_count': r.get('sw', 0),
                    'medals': {k: m.get(k, 0) for k in ('gold', 'silver', 'bronze', 'total')},
                })
        for c in ([] if lite else participated_champs):
            c_medals = medals_qs.filter(championship=c)
            c_medal_counts = c_medals.aggregate(
                gold=Count('id', filter=Q(medal_type='GOLD')),
                silver=Count('id', filter=Q(medal_type='SILVER')),
                bronze=Count('id', filter=Q(medal_type='BRONZE')),
                total=Count('id'),
            )
            c_results_count = results_qs.filter(championship=c).count()
            c_swimmer_ids = (results_qs.filter(championship=c, swimmer__is_relay_team=False)
                             .values_list('swimmer_id', flat=True).distinct())
            from swimmers.models import Swimmer as Sw
            c_swimmers = list(
                Sw.objects.filter(id__in=c_swimmer_ids)
                .values('id', 'name', 'sex')
                .order_by('name')
            )
            championships_participated.append({
                'id': c.id, 'name': c.name, 'date': c.date, 'pool': c.pool,
                'location': c.location,
                'classification': c.classification.name if c.classification else None,
                'results_count': c_results_count,
                'swimmers_count': len(c_swimmers),
                'swimmers': c_swimmers,
                'medals': c_medal_counts,
            })

        teams = [{
            'id': t.id, 'name': t.name, 'is_national_team': t.is_national_team,
        } for t in own_teams_qs]

        # Most participated swimmers — strictly international meets, no
        # fallback. Federations with only national meets show an empty list.
        intl_qs = (results_qs.filter(swimmer__is_relay_team=False)
                   .exclude(championship__classification__name='National'))
        from django.conf import settings as _mp_settings
        most_participated = [{
            'id': m['swimmer_id'], 'name': m['swimmer__name'],
            'sex': m['swimmer__sex'],
            'photo': (_mp_settings.MEDIA_URL + m['swimmer__photo']) if m['swimmer__photo'] else None,
            'championships_count': m['championships_count'],
        } for m in (intl_qs
                    .values('swimmer_id', 'swimmer__name', 'swimmer__sex', 'swimmer__photo')
                    .annotate(championships_count=Count('championship_id', distinct=True))
                    .order_by('-championships_count', 'swimmer__name')[:5])]

        # Trending swimmer: the federation's biggest climber in the Arab
        # ranking (best single-swim FINA points, individual swimmers,
        # ARAB+GCC region — same basis as country_battle) comparing the
        # ranking today vs the ranking 6 months ago.
        from datetime import timedelta
        trending = None
        cutoff = timezone.now().date() - timedelta(days=180)
        rank_base = Result.objects.filter(
            fina_points__isnull=False, swimmer__is_relay_team=False,
            is_hc=False, time_centiseconds__gt=0,
            swimmer__nationality__region__in=['ARAB', 'GCC'],
            championship__date__isnull=False)
        now_rows = list(rank_base.values('swimmer_id')
                        .annotate(best=Max('fina_points'))
                        .order_by('-best')[:300])
        prev_rows = list(rank_base.filter(championship__date__lt=cutoff)
                         .values('swimmer_id')
                         .annotate(best=Max('fina_points'))
                         .order_by('-best')[:300])
        now_rank = {r['swimmer_id']: i + 1 for i, r in enumerate(now_rows)}
        prev_rank = {r['swimmer_id']: i + 1 for i, r in enumerate(prev_rows)}
        _nat_kw = ({'nationality__region__in': _R} if is_arab_fed
                   else {'nationality': country})
        mine_names = dict(Swimmer.objects.filter(
            id__in=list(now_rank),
            **_nat_kw).values_list('id', 'name'))
        mine = set(mine_names)
        # Diversity: the overview shows 4 highlight cards (best performance,
        # most decorated, newest record, trending). Prefer a trending swimmer
        # who is NOT already featured in the other three, mirroring the
        # frontend's picks — one dominant star shouldn't fill every card.
        import re as _re

        def _nk(n):
            return ' '.join(sorted(_re.findall(r'[a-z]+', (n or '').lower())))
        featured = set()
        if top_swimmers:
            featured.add(_nk(top_swimmers[0]['name']))
        _tm = next((m for m in top_medalists
                    if _nk(m['name']) not in featured),
                   top_medalists[0] if top_medalists else None)
        if _tm:
            featured.add(_nk(_tm['name']))
        _recs = sorted([r for r in records if r['date']],
                       key=lambda r: r['date'], reverse=True)
        _nr = next((r for r in _recs if _nk(r['swimmer']) not in featured),
                   _recs[0] if _recs else None)
        if _nr:
            featured.add(_nk(_nr['swimmer']))
        preferred = {sid for sid in mine
                     if _nk(mine_names[sid]) not in featured}
        if preferred:
            mine = preferred
        best_mover = None          # (delta, -now_rank, sid) for max()
        best_new = None            # (-now_rank, sid) best-ranked new entrant
        for sid in mine:
            nr = now_rank[sid]
            if sid in prev_rank:
                delta = prev_rank[sid] - nr
                if delta != 0 and (best_mover is None
                                   or (delta, -nr) > best_mover[:2]):
                    best_mover = (delta, -nr, sid)
            elif best_new is None or -nr > best_new[0]:
                best_new = (-nr, sid)
        pick = None
        is_hot = False
        if best_mover and best_mover[0] > 0:
            pick, delta, is_new = best_mover[2], best_mover[0], False
        elif best_new:
            pick, delta, is_new = best_new[1], None, True
        else:
            # Nobody climbed and nobody is new: never present a dropper as
            # "trending". Fall back to the federation's best performer of
            # the last 6 months (highest-FINA recent swim).
            _hot_kw = ({} if is_arab_fed else {'nationality': country})
            _hot_qs = rank_base.filter(
                championship__date__gte=cutoff,
                **_hot_kw).order_by('-fina_points')
            _excl = [sid for sid, nm in mine_names.items()
                     if _nk(nm) in featured]
            hot = (_hot_qs.exclude(swimmer_id__in=_excl)
                   .values_list('swimmer_id', flat=True).first())
            if hot is None:
                hot = _hot_qs.values_list('swimmer_id', flat=True).first()
            if hot and hot in now_rank:
                pick, delta, is_new, is_hot = hot, None, False, True
        if pick:
            sw = Swimmer.objects.filter(id=pick).first()
            # Best recent swim; fall back to the all-time best so the card
            # never renders with empty event/time/points.
            recent_base = Result.objects.filter(
                swimmer_id=pick, fina_points__isnull=False,
                is_hc=False, time_centiseconds__gt=0)
            recent = (recent_base.filter(championship__date__gte=cutoff)
                      .select_related('event', 'championship')
                      .order_by('-fina_points').first())
            if recent is None:
                recent = (recent_base
                          .select_related('event', 'championship')
                          .order_by('-fina_points').first())
            trending = {
                'id': pick, 'name': sw.name, 'sex': sw.sex,
                'photo': sw.photo.url if sw.photo else None,
                'rank': now_rank[pick],
                'prev_rank': prev_rank.get(pick),
                'delta': delta, 'is_new': is_new, 'is_hot': is_hot,
                'best_event': recent.event.name if recent else None,
                'best_time': _fmt_cs(recent.time_centiseconds) if recent else None,
                'fina': recent.fina_points if recent else None,
                'championship': recent.championship.name if recent else None,
            }

        return Response({
            'country': ({
                'id': 'arab', 'name': 'Arab Aquatics Federation',
                'code': 'ARAB', 'region': 'ARAB', 'flag_url': None,
            } if is_arab_fed else CountrySerializer(country).data),
            'stats': stats,
            'demographics': demographics,
            'trending': trending,
            'medals': medal_counts,
            'medals_by_classification': medals_by_classification,
            'country_battle': country_battle,
            'most_participated': most_participated,
            'top_swimmers': top_swimmers,
            'season_best': season_best,
            'top_medalists': top_medalists,
            'top_medalists_international': top_medalists_international,
            'top_medalists_national': top_medalists_national,
            'best_times': best_times,
            'records': records,
            'championships_hosted': championships_hosted,
            'championships_participated': championships_participated,
            'teams': teams,
        })


    @action(detail=True, methods=['get'])
    def squad(self, request, pk=None):
        """GET /countries/<pk>/squad/?year=2024 — the swimmers who raced for
        this country in one season (calendar year), best first.

        Uses the country stamped on each result (who the swimmer REPRESENTED
        at that meet), so a swimmer who changed nationality stays in the old
        country's squads for the years they swam for it. Swimmers of the
        country with no swim on file yet are listed in the current year.
        Without ?year the latest season is returned.
        """
        from django.db.models import Max, Q
        from championships.models import Result
        from swimmers.models import Swimmer
        regions = ['ARAB', 'GCC']
        if pk == 'arab':   # the virtual pan-Arab federation
            scope = (Q(nationality__region__in=regions)
                     | Q(nationality__isnull=True, swimmer__nationality__region__in=regions))
            own = Q(nationality__region__in=regions)
        else:
            country = self.get_object()
            scope = Q(nationality=country) | Q(nationality__isnull=True, swimmer__nationality=country)
            own = Q(nationality=country)
        raced = Result.objects.filter(scope, swimmer__is_relay_team=False)
        years = set(raced.values_list('championship__date__year', flat=True).distinct())
        this_year = timezone.localdate().year
        unraced = list(Swimmer.objects.filter(own, is_relay_team=False, results__isnull=True)
                       .values_list('id', flat=True))
        if unraced:
            years.add(this_year)
        years = sorted(years, reverse=True)
        try:
            year = int(request.query_params.get('year') or 0)
        except ValueError:
            year = 0
        if year not in years:
            year = years[0] if years else None
        best = {}
        if year:
            best = dict(raced.filter(championship__date__year=year)
                        .values('swimmer_id').annotate(b=Max('fina_points'))
                        .values_list('swimmer_id', 'b'))
            if year == this_year:
                for sid in unraced:
                    best.setdefault(sid, None)
        swimmers = [{
            'id': s.id, 'name': s.name, 'sex': s.sex, 'birth_year': s.birth_year,
            'photo': s.photo.url if s.photo else None,
            'best_fina': best.get(s.id),
        } for s in Swimmer.objects.filter(id__in=list(best)).only('id', 'name', 'sex', 'birth_year', 'photo')]
        swimmers.sort(key=lambda r: (-(r['best_fina'] or 0), r['name']))
        return Response({'years': years, 'year': year, 'swimmers': swimmers})

    @action(detail=True, methods=['get'])
    def progression(self, request, pk=None):
        """Time progression for a country's swimmers by stroke."""
        # pk='arab' → the virtual pan-Arab federation (all ARAB+GCC nations)
        country = None if pk == 'arab' else self.get_object()
        _nat_kw = ({'nationality__region__in': ['ARAB', 'GCC']} if country is None
                   else {'nationality': country})
        from championships.models import Result
        from django.db.models import Min, Count

        view = request.query_params.get('view')
        if view in ('overview', 'event', 'records'):
            return self._progression_v2(request, country, view)

        stroke = request.query_params.get('stroke', 'Freestyle')
        pool = request.query_params.get('pool', 'LCM')

        # Find events for this stroke with best times by this country's swimmers
        event_stats = (
            Result.objects.filter(
                swimmer__is_relay_team=False,
                championship__pool=pool, event__is_relay=False,
                event__stroke=stroke, time_centiseconds__gt=0,
                **_nat_kw,
            )
            .values('event_id', 'event__name', 'event__sort_order')
            .annotate(count=Count('id'), best=Min('time_centiseconds'))
            .order_by('event__sort_order', 'event__distance')
        )

        lines = []
        for es in event_stats:
            # Fastest swim of each meet date → one point per meet, so the
            # chart shows the trend across meets. (Previously this took the
            # 5 most recent results — usually all from the same meet — which
            # collapsed into a single point.)
            rows = (
                Result.objects.filter(
                    swimmer__is_relay_team=False,
                    event_id=es['event_id'], championship__pool=pool,
                    event__is_relay=False, time_centiseconds__gt=0,
                    **_nat_kw,
                )
                .values('championship__date', 'championship__name',
                        'swimmer__name', 'time_centiseconds', 'fina_points')
                .order_by('championship__date', 'time_centiseconds')
            )
            best_by_date = {}
            for r in rows:
                d = r['championship__date']
                if d not in best_by_date:  # first per date = fastest (ordering)
                    best_by_date[d] = r
            points = [{
                'date': d.isoformat(),
                'time': _fmt_cs(best_by_date[d]['time_centiseconds']),
                'time_cs': best_by_date[d]['time_centiseconds'],
                'meet': best_by_date[d]['championship__name'],
                'swimmer': best_by_date[d]['swimmer__name'],
                'fina': best_by_date[d]['fina_points'],
            } for d in sorted(best_by_date)]
            if points:
                lines.append({
                    'event_id': es['event_id'],
                    'event_name': es['event__name'],
                    'points': points,
                })

        return Response(lines)

    def _progression_v2(self, request, country, view):
        """Season-based federation progression.

        view=overview  → per-event season-best matrix (heatmap data)
        view=event     → one event: yearly national best + top-8 depth
                         average + benchmark lines (Arab record, A/B cuts)
        view=records   → chronological national-best (record) timeline
        """
        from django.db.models import F, Window
        from django.db.models.functions import RowNumber, ExtractYear
        from championships.models import Result

        params = request.query_params
        sex = params.get('sex', 'M')
        pool = params.get('pool', 'LCM')
        _nat_kw = ({'nationality__region__in': ['ARAB', 'GCC']} if country is None
                   else {'nationality': country})
        base = Result.objects.filter(
            swimmer__is_relay_team=False,
            swimmer__sex=sex, championship__pool=pool,
            event__is_relay=False, time_centiseconds__gt=0,
            championship__date__isnull=False,
            **_nat_kw,
        )
        # Optional meet-level filter: a specific classification name, or
        # INTL = everything except domestic National/University/Other meets
        classification = params.get('classification')
        if classification == 'INTL':
            base = base.exclude(
                championship__classification__name__in=[
                    'National', 'University', 'Other'])
        elif classification:
            base = base.filter(
                championship__classification__name=classification)

        if view == 'overview':
            rows = (
                base.annotate(year=ExtractYear('championship__date'))
                .annotate(rn=Window(
                    RowNumber(),
                    partition_by=[F('event_id'), F('year')],
                    order_by=[F('time_centiseconds').asc(),
                              F('championship__date').asc()]))
                .filter(rn=1)
                .values('event_id', 'event__name', 'event__stroke',
                        'event__sort_order', 'event__distance', 'year',
                        'time_centiseconds', 'swimmer_id', 'swimmer__name',
                        'championship__name')
            )
            events, years = {}, set()
            for r in rows:
                ev = events.setdefault(r['event_id'], {
                    'event_id': r['event_id'], 'name': r['event__name'],
                    'stroke': r['event__stroke'],
                    '_sort': (r['event__sort_order'] or 0,
                              r['event__distance'] or 0),
                    'cells': {},
                })
                years.add(r['year'])
                ev['cells'][r['year']] = {
                    'time_cs': r['time_centiseconds'],
                    'time': _fmt_cs(r['time_centiseconds']),
                    'swimmer': r['swimmer__name'],
                    'swimmer_id': r['swimmer_id'],
                    'meet': r['championship__name'],
                }
            ev_list = sorted(events.values(), key=lambda e: e['_sort'])
            for e in ev_list:
                del e['_sort']
            return Response({'years': sorted(years), 'events': ev_list})

        event_id = params.get('event')
        if not event_id:
            return Response({'error': 'event query param is required'},
                            status=400)

        if view == 'event':
            qs = base.filter(event_id=event_id).annotate(
                year=ExtractYear('championship__date'))
            best_rows = list(
                qs.annotate(rn=Window(
                    RowNumber(), partition_by=[F('year')],
                    order_by=[F('time_centiseconds').asc(),
                              F('championship__date').asc()]))
                .filter(rn=1)
                .values('year', 'time_centiseconds', 'swimmer_id',
                        'swimmer__name', 'championship__name',
                        'championship__date', 'fina_points')
            )
            # Season best per swimmer → depth (top-8 average) per year
            swim_rows = (
                qs.annotate(rn=Window(
                    RowNumber(),
                    partition_by=[F('year'), F('swimmer_id')],
                    order_by=[F('time_centiseconds').asc()]))
                .filter(rn=1)
                .values('year', 'time_centiseconds')
            )
            depth = {}
            for r in swim_rows:
                depth.setdefault(r['year'], []).append(r['time_centiseconds'])

            seasons = []
            for b in sorted(best_rows, key=lambda x: x['year']):
                times = sorted(depth.get(b['year'], []))
                top8 = times[:8]
                avg = round(sum(top8) / len(top8)) if top8 else None
                seasons.append({
                    'year': b['year'],
                    'best_cs': b['time_centiseconds'],
                    'best': _fmt_cs(b['time_centiseconds']),
                    'swimmer': b['swimmer__name'],
                    'swimmer_id': b['swimmer_id'],
                    'meet': b['championship__name'],
                    'date': b['championship__date'],
                    'fina': b['fina_points'],
                    'top8_avg_cs': avg,
                    'top8_avg': _fmt_cs(avg) if avg else None,
                    'top8_count': len(top8),
                    'swimmers_count': len(times),
                })

            benchmarks = {}
            from records.models import Record
            rec = (Record.objects
                   .filter(record_type='ARAB', event_id=event_id, pool=pool,
                           swimmer__sex=sex)
                   .order_by('time_centiseconds')
                   .select_related('swimmer').first())
            if rec:
                benchmarks['arab_record'] = {
                    'time_cs': rec.time_centiseconds,
                    'time': _fmt_cs(rec.time_centiseconds),
                    'swimmer': rec.swimmer.name,
                }
            from qualifying_times.models import QualifyingTime
            qts = (QualifyingTime.objects
                   .filter(event_id=event_id, gender=sex, pool=pool)
                   .select_related('standard')
                   .order_by('-standard__year', 'standard_id'))
            first_std = None
            for t in qts:
                if first_std is None:
                    first_std = t.standard_id
                if t.standard_id != first_std:
                    continue
                benchmarks['cut_' + t.cut.lower()] = {
                    'time_cs': t.time_centiseconds,
                    'time': t.formatted_time,
                    'standard': t.standard.name,
                }
            return Response({'seasons': seasons, 'benchmarks': benchmarks})

        # view == 'records' — every time the national best improved
        rows = (base.filter(event_id=event_id)
                .values('championship__date', 'championship__name',
                        'swimmer_id', 'swimmer__name', 'time_centiseconds')
                .order_by('championship__date', 'time_centiseconds'))
        timeline, best = [], None
        for r in rows:
            cs = r['time_centiseconds']
            if best is None or cs < best:
                timeline.append({
                    'date': r['championship__date'],
                    'time_cs': cs, 'time': _fmt_cs(cs),
                    'swimmer': r['swimmer__name'],
                    'swimmer_id': r['swimmer_id'],
                    'meet': r['championship__name'],
                    'improved_cs': (best - cs) if best is not None else None,
                })
                best = cs
        return Response({'timeline': timeline})


class EventViewSet(viewsets.ModelViewSet):
    queryset = Event.objects.all()
    serializer_class = EventSerializer
    pagination_class = None

    def get_queryset(self):
        qs = super().get_queryset()
        # ?has_results=true → only events that have at least one result
        if self.request.query_params.get('has_results') == 'true':
            qs = qs.filter(results__isnull=False).distinct()
        return qs


class ChangeLogViewSet(viewsets.ReadOnlyModelViewSet):
    """Admin edit history with one-click undo. Admin-only.

    Lists recent manual edits (create/update/delete) and can revert any of
    them, restoring the previous field values and re-running the same medal
    recomputation the original edit triggered.
    """
    queryset = ChangeLog.objects.select_related('user')
    serializer_class = ChangeLogSerializer
    permission_classes = [IsAdmin]

    def get_queryset(self):
        qs = super().get_queryset()
        model_label = self.request.query_params.get('model_label')
        object_id = self.request.query_params.get('object_id')
        include_reverted = self.request.query_params.get('include_reverted')
        if model_label:
            qs = qs.filter(model_label=model_label)
        if object_id:
            qs = qs.filter(object_id=object_id)
        if include_reverted not in ('1', 'true', 'True'):
            qs = qs.filter(reverted=False)
        return qs

    @action(detail=True, methods=['post'])
    def revert(self, request, pk=None):
        cl = self.get_object()
        if cl.reverted:
            return Response({'error': 'This change was already undone.'}, status=400)
        try:
            model = apps.get_model(cl.model_label)
        except LookupError:
            return Response({'error': 'Unknown record type.'}, status=400)
        try:
            self._apply_revert(cl, model)
        except Exception as e:
            return Response({'error': f'Undo failed: {e}'}, status=400)
        cl.reverted = True
        cl.reverted_at = timezone.now()
        cl.save(update_fields=['reverted', 'reverted_at'])
        return Response({'status': 'reverted'})

    def _apply_revert(self, cl, model):
        is_result = cl.model_label == 'championships.result'
        is_swimmer = cl.model_label == 'swimmers.swimmer'
        is_champ = cl.model_label == 'championships.championship'

        if cl.action == 'create':
            # Undo a creation → delete the object.
            obj = model.objects.filter(pk=cl.object_id).first()
            if not obj:
                return
            champ = getattr(obj, 'championship', None) if is_result else None
            obj.delete()
            if champ:
                self._recompute_champ(champ)
            return

        if cl.action == 'delete':
            # Undo a deletion → recreate with the stored old values.
            values = {f: c['old'] for f, c in cl.changes.items()}
            obj = model(pk=cl.object_id, **values)
            if is_result:
                obj.manually_edited = True
            obj.save(force_insert=True)
            if is_result:
                self._recompute_champ(obj.championship)
            return

        # action == 'update' → restore the old field values.
        obj = model.objects.filter(pk=cl.object_id).first()
        if not obj:
            raise ValueError('the edited record no longer exists')
        for field, ch in cl.changes.items():
            setattr(obj, field, ch['old'])
        obj.save()

        if is_result:
            self._recompute_champ(obj.championship)
        elif is_champ:
            self._recompute_champ(obj)
        elif is_swimmer and 'nationality_id' in cl.changes:
            self._resync_swimmer_nationality(obj)

    @staticmethod
    def _recompute_champ(championship):
        from medals.utils import recompute_medals
        recompute_medals(championship)

    @staticmethod
    def _resync_swimmer_nationality(swimmer):
        from championships.models import Result, Championship
        from medals.models import Medal
        from records.models import Record
        from medals.utils import recompute_medals
        nid = swimmer.nationality_id
        Result.objects.filter(swimmer=swimmer).exclude(nationality_id=nid).update(nationality_id=nid)
        Medal.objects.filter(swimmer=swimmer).exclude(nationality_id=nid).update(nationality_id=nid)
        if swimmer.nationality_changes.exists():
            from swimmers.models import restamp_result_nationalities
            restamp_result_nationalities(swimmer)
        # Records follow the results' country: a national record moves to the
        # right country's book instead of being relabelled in place, and
        # hand-entered records keep the country the admin gave them.
        from records.sync import resync_swimmer_records
        resync_swimmer_records(swimmer)
        champ_ids = set(Result.objects.filter(swimmer=swimmer).values_list('championship_id', flat=True))
        for cid in champ_ids:
            recompute_medals(Championship.objects.get(id=cid))
