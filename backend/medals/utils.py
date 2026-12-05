"""Olympic-style medal awarding with proper tie handling.

Ranks use competition ranking: tied times share the same rank and the
following rank(s) are skipped (1, 2, 2, 4). Medals follow the Olympic
swimming rules: a tie for gold produces two golds, no silver, and the
next swimmer gets bronze; a tie for silver produces two silvers and no
bronze; a tie for bronze produces multiple bronzes.

Medals awarded here always carry a ``result`` FK. Manually entered
medals (result is NULL) are never touched.
"""
from collections import defaultdict

from django.db import transaction

from .models import Medal

_MEDAL_BY_RANK = {1: 'GOLD', 2: 'SILVER', 3: 'BRONZE'}

# Explicitly preliminary rounds never decide a podium — the final may live
# in a separate source file not yet imported (Egypt releases heats as
# several PDFs). Timed-final events carry 'Finals' or a blank round.
_PRELIM_ROUNDS = {'Prelims', 'Heats', 'Semifinals', 'Semis', 'Swim-off'}


def recompute_medals(championship):
    """Delete and re-award all result-backed medals for a championship.

    Returns the number of medals awarded.

    Runs inside one transaction and locks the championship row, so two
    concurrent recomputes (e.g. a re-import racing a publish) can never both
    delete-then-award and leave the meet with a doubled or half-built medal
    table — the second waits for the first to commit, then rebuilds cleanly.
    """
    from championships.models import Championship
    with transaction.atomic():
        Championship.objects.select_for_update().filter(pk=championship.pk).first()
        return _recompute_medals_locked(championship)


def _recompute_medals_locked(championship):
    Medal.objects.filter(championship=championship, result__isnull=False).delete()

    # Relay sheets print squad names differently from the profiles (middle
    # names as initials, or left out). Tie every leg to its profile first,
    # so each athlete of a relay podium gets their medal.
    from championships.relay_legs import LegResolver, link_relay_legs
    link_relay_legs(championship)
    leg_resolver = LegResolver(championship)

    # Manually entered medals (result is NULL) take precedence: don't
    # auto-award a second medal to the same swimmer for the same event.
    manual = set(
        Medal.objects.filter(championship=championship, result__isnull=True)
        .values_list('swimmer_id', 'event_id')
    )

    results = (championship.results
               .filter(is_hc=False, is_manual=False)
               .select_related('swimmer')
               .order_by('time_centiseconds'))

    # National meets (e.g. Tunisia championships) run Finale A/B/C — each
    # finale has its own podium, so B/C finals also award medals.
    cls_name = championship.classification.name if championship.classification_id else ''
    is_national = cls_name in ('National', 'Other')

    groups = defaultdict(list)
    for r in results:
        groups[(r.event_id, r.swimmer.sex, r.category)].append(r)

    medals = []

    def award(r, medal_type, scope='CATEGORY'):
        if (r.swimmer_id, r.event_id) in manual:
            return
        medals.append(Medal(
            swimmer=r.swimmer, championship=championship,
            event_id=r.event_id, medal_type=medal_type, result=r, scope=scope,
            nationality_id=r.nationality_id or r.swimmer.nationality_id,
        ))
        # Relays: each athlete on the squad also gets an individual
        # medal, so a relay counts once per swimmer in personal and
        # team/country tallies.
        if r.swimmer.is_relay_team:
            seen = set()
            for leg in (r.relay_swimmers or []):
                s = leg_resolver.resolve(leg, r)
                if not s or s.id in seen:
                    continue
                if (s.id, r.event_id) in manual:
                    continue
                seen.add(s.id)
                medals.append(Medal(
                    swimmer=s, championship=championship,
                    event_id=r.event_id, medal_type=medal_type, result=r,
                    scope=scope,
                    nationality_id=r.nationality_id or s.nationality_id,
                ))

    # Double podium (meets with foreign guest swimmers): guests medal from
    # the overall ranking, while host-country swimmers get their own
    # parallel podium — a guest gold does not cost the best host swimmer
    # their national title. Each swimmer medals from exactly one ranking,
    # so nobody is counted twice.
    host_country_id = (championship.country_id
                       if championship.has_double_podium else None)

    def award_podium(rows, scope='CATEGORY', source_rank=True):
        if host_country_id:
            host = [r for r in rows
                    if r.swimmer.nationality_id == host_country_id]
            guests = [r for r in rows
                      if r.swimmer.nationality_id != host_country_id]
            if host and guests:
                _award_ranked(guests, scope, keep_source_rank=source_rank)
                _award_ranked(host, scope)
                return
        _award_ranked(rows, scope, keep_source_rank=source_rank)

    def _award_ranked(rows, scope, keep_source_rank=False):
        if keep_source_rank and any(r.original_rank for r in rows):
            # The source PDF's placement is authoritative: a swimmer who
            # placed 5th keeps rank 5 even after other (e.g. non-Arab)
            # results were deleted, so nobody inherits a podium spot.
            #
            # But a single podium sometimes arrives with several rows
            # claiming the same place: a prelim/semi sheet mis-tagged as the
            # final, or a Final B section that restarts its numbering at 1.
            # Awarding each of them invents podium places (Slovakia GP: a
            # prelim 3rd became a phantom bronze). For each podium rank keep
            # only the fastest row(s); equal times are a genuine tie (a
            # shared gold, a dead heat) and are all kept.
            #
            # And a sheet sometimes numbers a dead heat 1, 2 instead of
            # 1, 1. Equal times share the better place — two golds, no
            # silver, and the swimmer placed 3rd keeps the bronze — exactly
            # as the time-ranked path below does.
            tied_rank = {}
            for r in rows:
                if r.original_rank and r.time_centiseconds > 0:
                    cur = tied_rank.get(r.time_centiseconds)
                    if cur is None or r.original_rank < cur:
                        tied_rank[r.time_centiseconds] = r.original_rank

            def place(r):
                if not r.original_rank:
                    return None
                return tied_rank.get(r.time_centiseconds, r.original_rank)

            best_time = {}
            for r in rows:
                if place(r) in _MEDAL_BY_RANK:
                    t = best_time.get(place(r))
                    if t is None or r.time_centiseconds < t:
                        best_time[place(r)] = r.time_centiseconds
            for r in rows:
                medal_type = _MEDAL_BY_RANK.get(place(r))
                if (medal_type is not None
                        and r.time_centiseconds == best_time[place(r)]):
                    award(r, medal_type, scope=scope)
            return

        # Competition ranking recomputed from times (legacy results with
        # no stored source rank, and host-only double podiums where the
        # source rank mixes hosts with guests).
        rows = sorted(rows, key=lambda r: r.time_centiseconds)
        for r in rows:
            rank = next(j for j, x in enumerate(rows)
                        if x.time_centiseconds == r.time_centiseconds) + 1
            medal_type = _MEDAL_BY_RANK.get(rank)
            if medal_type is None:
                break  # rows are time-sorted; no more medals in this group
            award(r, medal_type, scope=scope)

    # Events (per gender) that ran a final somewhere in this meet. A
    # heats-only *category* of such an event is a real podium (small
    # Tunisian categories swim Séries only); a heats-only *event* means
    # the finals file simply hasn't been imported yet (Egypt releases
    # heats as several PDFs) — award nothing until it arrives.
    finals_events = {(r.event_id, r.swimmer.sex) for r in results
                     if r.round_type == 'Finals'}

    for (event_id, sex, _category), group_rows in groups.items():
        rounds = {r.round_type for r in group_rows}
        award_sets = []
        if 'Finals' in rounds:
            award_sets.append([r for r in group_rows if r.round_type == 'Finals'])
            # Finale B has its own podium at national meets — except meets
            # flagged b_final_no_medals (Tunisian TC LCM nationals, where
            # only Finale A and the open podium award medals).
            if is_national and not championship.b_final_no_medals:
                cons = [r for r in group_rows if r.round_type == 'Consolation']
                if cons:
                    award_sets.append(cons)
            # Junior Final is a separate podium (younger swimmers
            # competing alongside the open final)
            jf = [r for r in group_rows if r.round_type == 'Junior Final']
            if jf:
                award_sets.append(jf)
            # Algerian mode: heats also award per-category medals
            if championship.heats_category_medals:
                heats = [r for r in group_rows
                         if r.round_type in ('Heats', 'Prelims')]
                if heats:
                    award_sets.append(heats)
        elif len(rounds) > 1:
            # Prelims/heats only from a multi-round meet: no final ranking.
            # Exception: heats_category_medals mode awards from heats too.
            if championship.heats_category_medals:
                heats = [r for r in group_rows
                         if r.round_type in ('Heats', 'Prelims')]
                if heats:
                    award_sets.append(heats)
            else:
                continue
        elif rounds <= _PRELIM_ROUNDS and (event_id, sex) not in finals_events:
            # Heats/semis of an event with no final yet: phantom medals.
            # Exception: heats_category_medals mode awards from heats too.
            if championship.heats_category_medals:
                award_sets.append(group_rows)
            else:
                continue
        else:
            award_sets.append(group_rows)

        for rows in award_sets:
            award_podium(rows)

    # TC ("toutes catégories") national meets award one extra open podium
    # per event across all age categories, on top of the per-category
    # podiums — the same swim can earn both a category and an open medal.
    # The open ranking is recomputed from times (original_rank is
    # per-category), pooling Finale A/B so every finalist competes.
    if is_national and championship.has_open_podium:
        open_groups = defaultdict(list)
        for r in results:
            open_groups[(r.event_id, r.swimmer.sex)].append(r)
        for group_rows in open_groups.values():
            rounds = {r.round_type for r in group_rows}
            if 'Finals' in rounds:
                # b_final_no_medals meets: Finale B athletes are excluded
                # from every podium, including the open/TC one
                pool_rounds = (('Finals',) if championship.b_final_no_medals
                               else ('Finals', 'Consolation'))
                rows = [r for r in group_rows
                        if r.round_type in pool_rounds]
            elif len(rounds) > 1 or rounds <= _PRELIM_ROUNDS:
                continue
            else:
                rows = group_rows
            # Open podium always re-ranks from times (original_rank is
            # per-category); the double-podium split still applies.
            award_podium(rows, scope='OPEN', source_rank=False)

    Medal.objects.bulk_create(medals)
    return len(medals)
