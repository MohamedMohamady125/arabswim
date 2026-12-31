from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    ROLE_CHOICES = [
        ('ADMIN', 'Admin'),
        ('ATHLETE', 'Athlete'),
        ('CLUB', 'Club'),
        ('ACADEMY', 'Academy'),
        ('FEDERATION', 'Federation'),
        ('COACH', 'Coach'),
        ('REFEREE', 'Referee'),
        ('VIEWER', 'Viewer'),
    ]
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='VIEWER')
    swimmer = models.OneToOneField(
        'swimmers.Swimmer', null=True, blank=True, on_delete=models.SET_NULL, related_name='account'
    )
    team = models.ForeignKey(
        'teams.Team', null=True, blank=True, on_delete=models.SET_NULL, related_name='accounts'
    )
    country = models.ForeignKey(
        'core.Country', null=True, blank=True, on_delete=models.SET_NULL, related_name='federation_accounts'
    )
    academy = models.ForeignKey(
        'academies.Academy', null=True, blank=True, on_delete=models.SET_NULL, related_name='accounts'
    )
    coach = models.OneToOneField(
        'coaches.Coach', null=True, blank=True, on_delete=models.SET_NULL, related_name='account'
    )
    referee = models.OneToOneField(
        'referees.Referee', null=True, blank=True, on_delete=models.SET_NULL, related_name='account'
    )
    # A "form only" account (created from a no-tabs invite) only ever sees a
    # single blank form of its entity — never the profile tabs or any other page.
    form_only = models.BooleanField(default=False)


def claim_document_path(instance, filename):
    import uuid
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else 'jpg'
    return f'claims/ids/{uuid.uuid4().hex}.{ext}'


class ProfileClaim(models.Model):
    STATUS_CHOICES = [('PENDING', 'Pending'), ('APPROVED', 'Approved'), ('DECLINED', 'Declined')]
    user = models.ForeignKey('core.User', on_delete=models.CASCADE, related_name='claims')
    swimmer = models.ForeignKey('swimmers.Swimmer', on_delete=models.CASCADE, related_name='claims')
    id_document = models.ImageField(upload_to=claim_document_path)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='PENDING')
    note = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        'core.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='reviewed_claims'
    )

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.user} → {self.swimmer} ({self.status})'


def photo_request_path(instance, filename):
    import uuid
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else 'jpg'
    return f'photo_requests/{uuid.uuid4().hex}.{ext}'


class PhotoRequest(models.Model):
    """Athlete submits a new profile photo; admin approves or rejects."""
    STATUS_CHOICES = [('PENDING', 'Pending'), ('APPROVED', 'Approved'), ('DECLINED', 'Declined')]
    swimmer = models.ForeignKey('swimmers.Swimmer', on_delete=models.CASCADE, related_name='photo_requests')
    user = models.ForeignKey('core.User', on_delete=models.CASCADE, related_name='photo_requests')
    photo = models.ImageField(upload_to=photo_request_path)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='PENDING')
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.swimmer.name} photo ({self.status})'


class SiteFeature(models.Model):
    """Launch toggles: admin can hide whole site sections until they're ready."""
    key = models.CharField(max_length=40, unique=True)
    enabled = models.BooleanField(default=True)

    def __str__(self):
        return f'{self.key}: {"on" if self.enabled else "off"}'


class ChangeLog(models.Model):
    """A single admin edit, kept so it can be undone. Stores the field-level
    diff (old -> new) plus enough context to revert and to show what changed."""
    ACTION_CHOICES = [('create', 'Create'), ('update', 'Update'), ('delete', 'Delete')]

    model_label = models.CharField(max_length=60)          # e.g. 'swimmers.swimmer'
    object_id = models.IntegerField()
    object_repr = models.CharField(max_length=200, blank=True, default='')
    action = models.CharField(max_length=10, choices=ACTION_CHOICES)
    changes = models.JSONField(default=dict)               # {field: {old, new}}
    user = models.ForeignKey(
        'core.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='change_logs'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    reverted = models.BooleanField(default=False)
    reverted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['model_label', 'object_id']),
            models.Index(fields=['-created_at']),
        ]

    def __str__(self):
        return f'{self.action} {self.model_label}#{self.object_id}'


class Country(models.Model):
    REGION_CHOICES = [('ARAB', 'Arab'), ('GCC', 'GCC'), ('OTHER', 'Other')]
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=3, unique=True)
    flag_url = models.CharField(max_length=255, blank=True, default='')
    region = models.CharField(max_length=10, choices=REGION_CHOICES, default='ARAB')
    # Regional zones: not every federation has them, and the ones that do name
    # them differently (Egypt "Zones", elsewhere "Leagues"…). has_zones hides
    # the federation page's zones tab; zone_label is the singular word.
    has_zones = models.BooleanField(default=True)
    zone_label = models.CharField(max_length=40, blank=True, default='Zone')
    # Federation contact card (shown in the federation profile header)
    federation_tagline = models.CharField(max_length=120, blank=True, default='')
    federation_phone = models.CharField(max_length=40, blank=True, default='')
    federation_email = models.CharField(max_length=120, blank=True, default='')
    federation_website = models.CharField(max_length=200, blank=True, default='')
    federation_address = models.CharField(max_length=200, blank=True, default='')
    # Federation social media links (full https links; see core/social.py)
    federation_instagram = models.CharField(max_length=200, blank=True, default='')
    federation_facebook = models.CharField(max_length=200, blank=True, default='')
    federation_youtube = models.CharField(max_length=200, blank=True, default='')
    federation_tiktok = models.CharField(max_length=200, blank=True, default='')
    federation_x = models.CharField(max_length=200, blank=True, default='')

    class Meta:
        verbose_name_plural = 'countries'
        ordering = ['name']

    def __str__(self):
        return self.name


class Event(models.Model):
    STROKE_CHOICES = [
        ('Freestyle', 'Freestyle'), ('Backstroke', 'Backstroke'),
        ('Butterfly', 'Butterfly'), ('Breaststroke', 'Breaststroke'),
        ('Individual Medley', 'Individual Medley'), ('Medley Relay', 'Medley Relay'),
        ('Freestyle Relay', 'Freestyle Relay'), ('Open Water', 'Open Water'),
    ]
    name = models.CharField(max_length=100, unique=True)
    distance = models.IntegerField()
    stroke = models.CharField(max_length=30, choices=STROKE_CHOICES)
    is_relay = models.BooleanField(default=False)
    sort_order = models.IntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'distance']

    def __str__(self):
        return self.name


def _invite_token():
    import secrets
    return secrets.token_urlsafe(24)


def _invite_expiry():
    import datetime
    from django.utils import timezone
    return timezone.now() + datetime.timedelta(days=Invite.VALID_DAYS)


class Invite(models.Model):
    """A single-use sign-up link the admin hands to ONE academy, club,
    federation or swimmer. Whoever opens it creates the account that owns
    that entity's page — the admin vouches for them by sending the link, so
    there is no password to pass around and no ID check."""
    KIND_CHOICES = [('ACADEMY', 'Academy'), ('CLUB', 'Club'),
                    ('FEDERATION', 'Federation'), ('ATHLETE', 'Swimmer'),
                    ('COACH', 'Coach'), ('REFEREE', 'Referee')]
    VALID_DAYS = 30

    token = models.CharField(max_length=64, unique=True, default=_invite_token, editable=False)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    academy = models.ForeignKey('academies.Academy', null=True, blank=True, on_delete=models.CASCADE, related_name='invites')
    team = models.ForeignKey('teams.Team', null=True, blank=True, on_delete=models.CASCADE, related_name='invites')
    country = models.ForeignKey('core.Country', null=True, blank=True, on_delete=models.CASCADE, related_name='invites')
    swimmer = models.ForeignKey('swimmers.Swimmer', null=True, blank=True, on_delete=models.CASCADE, related_name='invites')
    coach = models.ForeignKey('coaches.Coach', null=True, blank=True, on_delete=models.CASCADE, related_name='invites')
    referee = models.ForeignKey('referees.Referee', null=True, blank=True, on_delete=models.CASCADE, related_name='invites')
    created_by = models.ForeignKey('core.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='invites_created')
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(default=_invite_expiry)
    revoked = models.BooleanField(default=False)
    # False = a 'form only' invite: the account it creates sees only a blank
    # form of the entity (name shown, everything else to fill), no tabs.
    show_tabs = models.BooleanField(default=True)
    used_at = models.DateTimeField(null=True, blank=True)
    used_by = models.ForeignKey('core.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='invite_used')

    class Meta:
        ordering = ['-created_at']

    # which field holds the entity for each kind
    TARGET_FIELD = {'ACADEMY': 'academy', 'CLUB': 'team', 'FEDERATION': 'country',
                    'ATHLETE': 'swimmer', 'COACH': 'coach', 'REFEREE': 'referee'}

    @property
    def target(self):
        return getattr(self, self.TARGET_FIELD[self.kind])

    @property
    def status(self):
        from django.utils import timezone
        if self.used_at:
            return 'USED'
        if self.revoked:
            return 'REVOKED'
        if self.expires_at <= timezone.now():
            return 'EXPIRED'
        return 'PENDING'

    def __str__(self):
        return f'{self.get_kind_display()} invite for {self.target} ({self.status})'

