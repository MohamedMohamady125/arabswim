"""Auto-detect records from results.

When a result is created or imported, check if it beats the existing
record for any applicable scope (NATIONAL, ARAB, GCC). If so, create
or update the Record entry.
"""
from datetime import timedelta

from .models import Record


# Map swimmer nationality region to which record scopes they can break
REGION_SCOPES = {
    'ARAB': ['NATIONAL', 'ARAB'],
    'GCC': ['NATIONAL', 'ARAB', 'GCC'],
}


def result_swim_date(result):
    """The exact calendar day a result was swum.

    A meet can span several days; the record must show the day of the swim,
    not the meet's opening day. The day comes from the meet program
    (``ProgramItem``): the day that event — for the swimmer's gender,
    preferring the Finals session — is scheduled, mapped onto the meet's date
    range (Day 1 = ``championship.date``). Falls back to the meet start date
    when the program is absent or can't pin a single day.
    """
    champ = result.championship if result.championship_id else None
    if not champ or not champ.date:
        return None
    base = champ.date
    from championships.models import ProgramItem
    items = ProgramItem.objects.filter(championship_id=champ.id, event_id=result.event_id)
    sex = result.swimmer.sex if result.swimmer_id else ''
    if sex in ('M', 'F'):
        items = items.filter(gender__in=[sex, 'X'])
    finals = items.filter(session='FINALS')
    source = finals if finals.exists() else items
    days = set(source.values_list('day', flat=True))
    if len(days) == 1:
        return base + timedelta(days=days.pop() - 1)
    return base


def check_and_update_records(result):
    """Check if a result breaks any existing records and update accordingly.

    Called after result creation (import or manual add).
    Returns a list of record types broken.
    """
    if result.is_hc or result.time_centiseconds <= 0:
        return []
    if result.event.is_relay and result.event.distance < 400:
        return []  # 4x50 relays don't count for records

    swimmer = result.swimmer
    if swimmer.is_relay_team:
        # For relays, the "swimmer" is the team placeholder — still check
        pass

    nat = result.nationality or swimmer.nationality
    if not nat:
        return []

    # Open-water swims live in their own virtual "pool" so they never
    # compete with pool times for the same distance/stroke.
    if result.event.stroke == 'Open Water':
        pool = 'OW'
    else:
        pool = result.championship.pool if result.championship_id else 'LCM'
    event = result.event
    time_cs = result.time_centiseconds
    meet_date = result_swim_date(result)
    meet_name = result.championship.name if result.championship_id else ''
    location = result.championship.location if result.championship_id else ''

    # First-leg relay rule: only the swimmer who swam the FIRST leg (standing
    # dive) gets their split treated as an individual time — check records on
    # the individual event with the split time instead of the relay event.
    if event.is_relay and not swimmer.is_relay_team:
        from championships.models import relay_first_leg_split_cs
        split_cs = relay_first_leg_split_cs(result, swimmer.name, swimmer.id)
        if split_cs:
            # Find the individual event (e.g. "100 M Freestyle" from "4x100 M Freestyle Relay")
            ind_distance = event.distance // 4 if event.distance else 0
            if ind_distance:
                from core.models import Event as EventModel
                ind_event = EventModel.objects.filter(
                    distance=ind_distance, stroke=event.stroke,
                    is_relay=False).first()
                if ind_event:
                    event = ind_event
                    time_cs = split_cs

    # Determine which scopes this swimmer can break records in
    scopes = []
    region = nat.region if nat else ''

    # Only track records for Arab/GCC swimmers
    if region not in ('ARAB', 'GCC'):
        return []

    # National record
    scopes.append(('NATIONAL', nat.id))

    # Regional records
    scopes.append(('ARAB', None))
    if region == 'GCC':
        scopes.append(('GCC', None))

    # Candidate swims this result contributes: the race itself, plus its
    # lead-in splits — a time from the START of a longer race at a shorter
    # standard distance is official for that distance (first 50 of a 100
    # can break the 50 record; user rule 2026-11-04).
    candidates = [(event, time_cs)]
    if not result.event.is_relay and pool != 'OW':
        from .intermediates import sync_intermediate_times
        for it in sync_intermediate_times(result):
            candidates.append((it.event, it.time_centiseconds))

    # Records only exist for standard competition distances. Drop any candidate
    # (the swim itself or a lead-in split) swum at a non-standard distance — a
    # 25 m split, say — so it can never mint a record.
    from .standards import is_standard_event
    candidates = [(e, c) for (e, c) in candidates if is_standard_event(e, pool)]
    if not candidates:
        return []

    broken = []
    for cand_event, cand_cs in candidates:
        for scope, country_id in scopes:
            # Find existing record for this event + scope + pool
            existing = Record.objects.filter(
                event=cand_event,
                record_type=scope,
                pool=pool,
            )
            if scope == 'NATIONAL' and country_id:
                existing = existing.filter(country_id=country_id)

            # Filter by gender. Relay records are stored on a per-sex placeholder
            # swimmer and share one Event across M/F/X, so they MUST be filtered by
            # sex too — otherwise a men's relay record blocks or (via the prune
            # below) deletes the women's relay record for the same event.
            existing = existing.filter(swimmer__sex=swimmer.sex)

            best = existing.order_by('time_centiseconds').first()

            if best and cand_cs >= best.time_centiseconds:
                continue  # Not a record

            rec_date = meet_date or __import__('datetime').date.today()

            # This swim is the new standing record for the scope: demote the
            # previous current record(s) so the "new records" list
            # (is_new=True) shows only the latest, not every record ever
            # broken here.
            existing.filter(is_new=True, source='AUTO').update(is_new=False)

            # New record! Create it
            Record.objects.create(
                swimmer=swimmer,
                event=cand_event,
                record_type=scope,
                pool=pool,
                time_centiseconds=cand_cs,
                location=location,
                meet_name=meet_name,
                country=nat,
                result_date=rec_date,
                result=result,
                is_new=True,
            )
            broken.append(scope)

            # Meets are not always imported in chronological order. If this
            # record predates existing rows that are SLOWER, those rows were
            # never actually records — prune them so history stays clean.
            # Hand-entered records are the admin's word and are never pruned.
            existing.filter(result_date__gte=rec_date, time_centiseconds__gt=cand_cs,
                            source='AUTO').delete()

    return broken
