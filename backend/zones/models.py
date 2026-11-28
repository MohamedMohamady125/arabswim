from django.db import models

from core.models import Country


class Zone(models.Model):
    """A regional swimming zone (e.g. Cairo Swimming Zone) — a governing body
    within a country, mirroring the club profile fields so the frontend reuses
    the club tabs. Kept out of the teams table so zones never enter team
    rankings / medal standings / stats / importer name-matching."""
    name = models.CharField(max_length=200)
    country = models.ForeignKey(Country, on_delete=models.PROTECT,
                                related_name='zones')
    logo = models.ImageField(upload_to='zones/logos/', blank=True, null=True)
    banner = models.ImageField(upload_to='zones/banners/', blank=True, null=True)
    founded_year = models.IntegerField(blank=True, null=True)
    description = models.TextField(blank=True, default='')
    website = models.URLField(blank=True, default='')
    address = models.TextField(blank=True, default='')
    email = models.EmailField(blank=True, default='')
    phone = models.CharField(max_length=30, blank=True, default='')
    instagram_url = models.CharField(max_length=200, blank=True, default='')
    facebook_url = models.CharField(max_length=200, blank=True, default='')
    youtube_url = models.CharField(max_length=200, blank=True, default='')
    tiktok_url = models.CharField(max_length=200, blank=True, default='')
    x_url = models.CharField(max_length=200, blank=True, default='')
    # Admin set this zone's country by hand — imports must never change it.
    country_manually_set = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['country', 'name']
        unique_together = ('country', 'name')

    def __str__(self):
        return self.name


class ZoneBoardMember(models.Model):
    zone = models.ForeignKey(Zone, on_delete=models.CASCADE,
                             related_name='board_members')
    name = models.CharField(max_length=200)
    role = models.CharField(max_length=100, blank=True, default='',
        help_text='e.g. President, Vice President, Secretary General, Treasurer')
    photo = models.ImageField(upload_to='zones/board/', blank=True, null=True)
    email = models.EmailField(blank=True, default='')
    phone = models.CharField(max_length=30, blank=True, default='')
    bio = models.TextField(blank=True, default='')
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return f'{self.name} — {self.zone.name}'


class ZoneTrophy(models.Model):
    zone = models.ForeignKey(Zone, on_delete=models.CASCADE,
                             related_name='trophies')
    name = models.CharField(max_length=200)
    year = models.IntegerField()

    class Meta:
        ordering = ['-year']
        verbose_name_plural = 'zone trophies'

    def __str__(self):
        return f'{self.name} ({self.year})'
