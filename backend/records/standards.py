"""Single source of truth for which events are eligible for records.

Records only exist for standard World Aquatics competition distances. A swim
at a non-standard distance (for example a 25 m split or time trial) is never a
record: it is never auto-created, never restored into a book, and never shown
in any computed record endpoint. Import `is_standard_event` from everywhere
record eligibility is decided so the rule lives in one place.
"""

# Standard individual distances per stroke, in metres.
#   Freestyle: 50/100/200/400/800/1500
#   Back/Breast/Fly: 50/100/200
#   Individual Medley: 200/400 (100 IM is short-course only — see below)
# Relay events store the TOTAL distance (4x100 = 400):
#   Freestyle relay: 4x50/4x100/4x200 -> 200/400/800
#   Medley relay:    4x50/4x100       -> 200/400
STANDARD_DISTANCES = {
    'Freestyle': {50, 100, 200, 400, 800, 1500},
    'Backstroke': {50, 100, 200},
    'Breaststroke': {50, 100, 200},
    'Butterfly': {50, 100, 200},
    'Individual Medley': {200, 400},
    'Freestyle Relay': {200, 400, 800},
    'Medley Relay': {200, 400},
}


def is_standard_event(event, pool=None):
    """True when `event` is a standard, record-eligible event.

    `pool` ('LCM' / 'SCM' / 'OW') only matters for the 100 Individual Medley,
    which exists as a short-course (SCM) event only. Open-water events are not
    policed here — their distances vary by venue — so they always pass.
    """
    stroke = getattr(event, 'stroke', None)
    distance = getattr(event, 'distance', None)
    if stroke == 'Open Water':
        return True
    allowed = STANDARD_DISTANCES.get(stroke)
    if allowed is None:
        return False
    if distance in allowed:
        return True
    # 100 IM is a short-course-only event.
    if stroke == 'Individual Medley' and distance == 100 and pool == 'SCM':
        return True
    return False


def standard_event_ids(pool=None):
    """Set of Event ids that are record-eligible for `pool`."""
    from core.models import Event
    return {e.id for e in Event.objects.all() if is_standard_event(e, pool)}


def nonstandard_records_qs():
    """Record rows whose event is NOT record-eligible for the row's own pool.

    Pool-aware: a 100 IM record is bad data in LCM but legitimate in SCM.
    Returns a Record queryset so callers can count, list or (carefully) clean.
    """
    from .models import Record
    bad_ids = [r.id for r in Record.objects.select_related('event')
               if not is_standard_event(r.event, r.pool)]
    return Record.objects.filter(id__in=bad_ids)
