from django.db import models
from championships.models import Championship


class CalendarEvent(models.Model):
    EVENT_TYPE_CHOICES = [
        ('CHAMPIONSHIP', 'Championship'),
        ('MEET', 'Meet'),
        ('CUSTOM', 'Custom'),
    ]
    title = models.CharField(max_length=200)
    date = models.DateField()
    end_date = models.DateField(blank=True, null=True)
    event_type = models.CharField(max_length=20, choices=EVENT_TYPE_CHOICES, default='CUSTOM')
    championship = models.ForeignKey(Championship, on_delete=models.SET_NULL, blank=True, null=True, related_name='calendar_events')
    # CUSTOM entries only (congress, training camp…): pins the entry to one
    # federation's page. Meet entries take their countries from the
    # championship (host + participating_countries), never from this field.
    country = models.ForeignKey('core.Country', on_delete=models.SET_NULL, blank=True, null=True, related_name='custom_calendar_events')
    # CUSTOM entries only: pins the entry to one club or academy page on top
    # of the federation pin above (a club open day, an academy clinic…).
    # Clubs (and academy-flagged teams) live in teams.Team; standalone
    # academies live in academies.Academy — one pin, two possible targets.
    team = models.ForeignKey('teams.Team', on_delete=models.SET_NULL, blank=True, null=True, related_name='custom_calendar_events')
    academy = models.ForeignKey('academies.Academy', on_delete=models.SET_NULL, blank=True, null=True, related_name='custom_calendar_events')
    description = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['date']

    def __str__(self):
        return f'{self.title} ({self.date})'
