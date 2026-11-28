from django.db import models
from core.models import Country


class Team(models.Model):
    name = models.CharField(max_length=200, unique=True)
    # Nullable for exactly one virtual row: the "Arab Aquatics Federation"
    # national team that backs the pan-Arab federation page's Board tab.
    country = models.ForeignKey(Country, on_delete=models.PROTECT,
                                related_name='teams', null=True, blank=True)
    logo = models.ImageField(upload_to='teams/logos/', blank=True, null=True)
    banner = models.ImageField(upload_to='teams/banners/', blank=True, null=True)
    founded_year = models.IntegerField(blank=True, null=True)
    description = models.TextField(blank=True, default='')
    website = models.URLField(blank=True, default='')
    address = models.TextField(blank=True, default='')
    email = models.EmailField(blank=True, default='')
    phone = models.CharField(max_length=30, blank=True, default='')
    # Social media links (stored as full https links; see core/social.py)
    instagram_url = models.CharField(max_length=200, blank=True, default='')
    facebook_url = models.CharField(max_length=200, blank=True, default='')
    youtube_url = models.CharField(max_length=200, blank=True, default='')
    tiktok_url = models.CharField(max_length=200, blank=True, default='')
    x_url = models.CharField(max_length=200, blank=True, default='')
    is_national_team = models.BooleanField(default=False)
    # Swimming academy (private swim school with squads) rather than a
    # traditional club — listed on the Academies page, labelled "Academy"
    is_academy = models.BooleanField(default=False)
    # Admin set this club's country by hand — imports must never change it
    country_manually_set = models.BooleanField(default=False)
    # The regional zone this club belongs to (admin-tagged; imports never set it)
    zone = models.ForeignKey('zones.Zone', on_delete=models.SET_NULL, null=True, blank=True, related_name='clubs')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Trophy(models.Model):
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name='trophies')
    name = models.CharField(max_length=200)
    year = models.IntegerField()

    class Meta:
        ordering = ['-year']
        verbose_name_plural = 'trophies'

    def __str__(self):
        return f'{self.name} ({self.year})'


class TrainingSession(models.Model):
    """A training slot on a club's or academy's monthly training calendar."""
    team = models.ForeignKey(Team, on_delete=models.CASCADE,
                             related_name='training_sessions', null=True, blank=True)
    academy = models.ForeignKey('academies.Academy', on_delete=models.CASCADE,
                                related_name='training_sessions', null=True, blank=True)
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField(blank=True, null=True)
    location = models.CharField(max_length=200, blank=True, default='')
    coach_name = models.CharField(max_length=200, blank=True, default='')
    group_name = models.CharField(max_length=200, blank=True, default='',
        help_text='Training group / squad name, e.g. First Team')
    age_group = models.CharField(max_length=100, blank=True, default='',
        help_text='e.g. U12, 13-14, Seniors')
    notes = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['date', 'start_time']

    def __str__(self):
        owner = self.team or self.academy
        return f'{owner} — {self.date} {self.start_time}'


class BoardMember(models.Model):
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name='board_members')
    name = models.CharField(max_length=200)
    role = models.CharField(max_length=100, blank=True, default='',
        help_text='e.g. President, Vice President, Secretary General, Treasurer')
    photo = models.ImageField(upload_to='teams/board/', blank=True, null=True)
    email = models.EmailField(blank=True, default='')
    phone = models.CharField(max_length=30, blank=True, default='')
    bio = models.TextField(blank=True, default='')
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return f'{self.name} — {self.team.name}'
