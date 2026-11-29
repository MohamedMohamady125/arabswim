"""Member-club aggregation for a Zone.

A club is identified by its *name* (``Result.team`` / ``Swimmer.club`` are text,
matched case-insensitively), so "the data for a zone" is "the data for the set
of its member-club names." These helpers mirror the per-team helpers on
``teams.views.TeamViewSet`` (``_roster_ids``, ``_other_arab_club_names``,
``_full_report_results``, ``_full_report_medals``) with one club name widened to
the member-club set, so a single-club zone's aggregate equals that club's own.
"""
from django.db.models.functions import Lower

from championships.models import Result
from medals.models import Medal
from teams.models import Team


def member_club_names(zone):
    """Names of the clubs assigned to this zone."""
    return list(Team.objects.filter(zone=zone).values_list('name', flat=True))


def roster_ids(zone):
    """Swimmer ids (non-relay) who have raced for a member club."""
    lowered = [n.lower() for n in member_club_names(zone)]
    if not lowered:
        return []
    return list(
        Result.objects.annotate(team_lc=Lower('team'))
        .filter(team_lc__in=lowered, swimmer__is_relay_team=False)
        .order_by()  # clear model ordering so DISTINCT dedupes swimmer_id alone
        .values_list('swimmer_id', flat=True).distinct()
    )


def non_member_arab_club_names(zone):
    """Non-national club names that are NOT members of this zone.

    Mirrors ``TeamViewSet._other_arab_club_names`` (all non-national clubs
    except the subject) generalized to "except the member set" — so a roster
    swimmer's swims for clubs outside the zone are excluded from its reports.
    """
    member_lower = [n.lower() for n in member_club_names(zone)]
    return list(
        Team.objects.filter(is_national_team=False)
        .annotate(name_lc=Lower('name'))
        .exclude(name_lc__in=member_lower)
        .values_list('name', flat=True)
    )


def full_report_results(zone):
    """Results of roster swimmers, excluding swims for non-member clubs.

    Includes member clubs, foreign clubs and national teams; excludes other
    clubs in our system that are not members of this zone.
    """
    qs = Result.objects.filter(swimmer_id__in=roster_ids(zone))
    excl = [n.lower() for n in non_member_arab_club_names(zone)]
    if excl:
        qs = qs.annotate(team_lc=Lower('team')).exclude(team_lc__in=excl)
    return qs


def full_report_medals(zone):
    """Medals of roster swimmers, excluding medals won for non-member clubs."""
    qs = Medal.objects.filter(swimmer_id__in=roster_ids(zone), result__isnull=False)
    excl = [n.lower() for n in non_member_arab_club_names(zone)]
    if excl:
        qs = qs.annotate(team_lc=Lower('result__team')).exclude(team_lc__in=excl)
    return qs
