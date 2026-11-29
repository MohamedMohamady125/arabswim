from django.db import migrations


def forward(apps, schema_editor):
    """Remove pre-seeded zones. Only zones with no member clubs and no
    championships are deleted, so any zone an admin already built is kept."""
    Zone = apps.get_model('zones', 'Zone')
    Team = apps.get_model('teams', 'Team')
    Championship = apps.get_model('championships', 'Championship')
    used = set(Team.objects.exclude(zone__isnull=True).values_list('zone_id', flat=True))
    used |= set(Championship.objects.exclude(zone__isnull=True).values_list('zone_id', flat=True))
    Zone.objects.exclude(id__in=used).delete()


def backward(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ('zones', '0002_seed_zones'),
        ('teams', '0011_team_zone'),
        ('championships', '0039_championship_zone'),
    ]
    operations = [migrations.RunPython(forward, backward)]
