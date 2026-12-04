"""
Import service — orchestrates parsing, matching, and saving swim results.

Flow:
1. User uploads file
2. System parses and extracts structured data (preview)
3. System matches swimmers to existing DB entries
4. User reviews matches, confirms or adjusts
5. System saves confirmed data to DB
"""
import re
from datetime import date, timedelta
from django.db import transaction

from .parsers.detector import detect_and_parse, detect_and_parse_upload
from .matcher import (match_all_results, find_matching_swimmer,
                      resolve_country, resolve_or_stub_country)
from swimmers.models import Swimmer
from championships.models import Championship, Result
from core.models import Event, Country


# Map keywords in meet names to country codes
MEET_COUNTRY_KEYWORDS = {
    'liban': 'LBN', 'lebanon': 'LBN', 'lebanese': 'LBN',
    'algérie': 'ALG', 'algeria': 'ALG', 'algérien': 'ALG',
    'tunisie': 'TUN', 'tunisia': 'TUN', 'tunisien': 'TUN',
    'maroc': 'MAR', 'morocco': 'MAR', 'marocain': 'MAR', 'trone': 'MAR',
    'egypt': 'EGY', 'egypte': 'EGY', 'egyptian': 'EGY',
    'jordan': 'JOR', 'jordanie': 'JOR',
    'kuwait': 'KWT', 'koweït': 'KWT',
    'saudi': 'KSA', 'saoudite': 'KSA',
    'qatar': 'QAT',
    'bahrain': 'BHR', 'bahreïn': 'BHR',
    'oman': 'OMA',
    'emirates': 'UAE', 'émirats': 'UAE', 'dubai': 'UAE', 'hamilton': 'UAE',
    'iraq': 'IRQ', 'irak': 'IRQ',
    'syria': 'SYR', 'syrie': 'SYR',
    'palestine': 'PLE',
    'yemen': 'YEM', 'yémen': 'YEM',
    'libya': 'LBY', 'libye': 'LBY',
    'sudan': 'SUD', 'soudan': 'SUD',
    'oran': 'ALG', 'setif': 'ALG', 'alger': 'ALG',
    'rades': 'TUN', 'tunis': 'TUN',
    'marrakech': 'MAR', 'casablanca': 'MAR', 'rabat': 'MAR',
    'doha': 'QAT', 'manama': 'BHR',
}


def source_rank(value):
    """Coerce a parsed rank/place ('1', '1.', 'DSQ', '') to int or None."""
    try:
        rank = int(re.sub(r'[^\d]', '', str(value or '')) or 0)
    except (TypeError, ValueError):
        return None
    return rank or None


# Compound-surname particles: when one of these sits directly before the
# last word of a name, it belongs to the surname ("Maha Al Shehhi" ->
# surname "Al Shehhi", "Sara Ben Ali" -> surname "Ben Ali").
SURNAME_PARTICLES = {
    'AL', 'EL', 'BEN', 'BIN', 'BOU', 'ABOU', 'ABU', 'ABD', 'ABDEL',
    'ABDUL', 'OULD', 'VAN', 'DER', 'DE', 'DA', 'DI', 'DEL', 'LA', 'LE',
}


def uppercase_surname(name):
    """Uppercase the trailing surname of a "Given Surname" name.

    Site convention is "Given SURNAME". Some PDFs emit names without any
    uppercase surname ("Dora Buklu") — this fixes them to "Dora BUKLU".
    Compound particles directly before the last word are part of the
    surname; single-letter initials stay as given-name parts
    ("Saba A A H Sultan" -> "Saba A A H SULTAN"). Single-word names are
    left untouched (given/surname can't be told apart).
    """
    words = name.split()
    if len(words) < 2:
        return name
    start = len(words) - 1
    while start > 1 and words[start - 1].upper() in SURNAME_PARTICLES:
        start -= 1
    return ' '.join(words[:start] + [w.upper() for w in words[start:]])


def egyptian_name_format(name):
    """Format an Egyptian swimmer name: first name stays as-is, ALL
    subsequent words are uppercased.

    Egyptian swimmers typically have multi-part names (father, grandfather,
    family) and the site convention for Egypt is "Given REST ALL CAPS":
    "Ahmed MOHAMED HASSAN EL SAYED" not "Ahmed Mohamed Hassan EL SAYED".
    """
    words = name.split()
    if len(words) < 2:
        return name
    return words[0] + ' ' + ' '.join(w.upper() for w in words[1:])


def normalize_swimmer_name(text):
    """Normalize a swimmer name to "Given SURNAME" convention.

    Uses the UPPERCASE convention: all-caps words are the surname.
    If the surname is leading (wrong order), flips to trailing.
    Examples:
      "MOESCH Annaliesa"         → "Annaliesa MOESCH"
      "Freya ANDERSON"           → "Freya ANDERSON"  (already correct)
      "BEN AJMIA Mohamed Khalil" → "Mohamed Khalil BEN AJMIA"
      "Dora Buklu"               → "Dora BUKLU"  (no caps → uppercase last)
    """
    if not text or not isinstance(text, str):
        return text or ''
    # Strip rank/DQ/DNS prefixes that slipped through parsing
    text = re.sub(r'^-{2,}\s*', '', text)
    text = re.sub(r'\s+', ' ', text).strip()
    if not text:
        return ''
    words = text.split()
    has_upper_word = any(w.isupper() and len(w) > 1 for w in words)
    has_mixed_word = any(not w.isupper() and any(c.isalpha() for c in w) for w in words)
    if has_upper_word and has_mixed_word:
        # Name has case distinction — check if surname is leading (wrong)
        # and auto-fix to "Given SURNAME" order.
        return _ensure_given_surname_order(text)
    # No uppercase surname in the source ("Dora Buklu", "DORA BUKLU",
    # "dora buklu"): title-case, then uppercase the surname so every
    # import ends up on the "Given SURNAME" convention.
    return uppercase_surname(normalize_name(text))


def _is_surname_token(w):
    """True for tokens that belong to a surname block: uppercase words
    (SMITH, LE, BEN) and bare punctuation connectors (-, –)."""
    if not any(c.isalpha() for c in w):
        return True  # pure punctuation like "-"
    return w.isupper() and len(w) > 1


def _ensure_given_surname_order(name):
    """If uppercase (surname) words are at the start, move them to the end.

    "MOESCH Annaliesa"         → "Annaliesa MOESCH"
    "LE FALHER Asma"           → "Asma LE FALHER"
    "SRISA - ARD Jenjira"      → "Jenjira SRISA - ARD"
    "Freya ANDERSON"           → "Freya ANDERSON"  (already correct)
    "Mohamed Khalil BEN AJMIA" → "Mohamed Khalil BEN AJMIA" (correct)
    """
    words = name.split()
    if len(words) < 2:
        return name

    # Count leading surname tokens (uppercase words + connectors like "-")
    leading = 0
    for w in words:
        if _is_surname_token(w):
            leading += 1
        else:
            break
    # Count trailing surname tokens
    trailing = 0
    for w in reversed(words):
        if _is_surname_token(w):
            trailing += 1
        else:
            break
    total_surname = sum(1 for w in words if w.isupper() and len(w) > 1)

    if leading == 0 or total_surname == 0:
        return name
    if trailing >= total_surname:
        # All uppercase words are trailing — already correct
        return name
    if leading < len(words) and all(
            _is_surname_token(w) for w in words[:leading]):
        # All surname tokens are leading — flip
        surname = words[:leading]
        given = words[leading:]
        return ' '.join(given + surname)
    return name


def _name_tokens(name):
    """Alpha word tokens of a name, lowercased (punctuation dropped)."""
    cleaned = re.sub(r"[^\w\s'’.\-]", ' ', name or '')
    return [t.lower() for t in cleaned.split() if any(c.isalpha() for c in t)]


def decide_meet_name_flip(names_and_years):
    """Decide whether a meet's swimmer names are in the wrong order, using
    already-registered swimmer profiles as the ground truth.

    Every Arab meet we import contains at least one swimmer who already has a
    profile on the site. Those existing profiles are stored in the correct
    order ("Given SURNAME"). We match each meet name to an existing profile by
    its token *set* (order-independent) + birth year, then check whether the
    meet lists that swimmer's family name first or last:

      • meet's leading token == profile's leading token  → order agrees (keep)
      • meet's leading token == profile's trailing token → order reversed (flip)

    A majority vote across all matched reference swimmers decides the whole
    meet. Returns 'flip', 'keep', or None (no usable reference found).
    """
    from swimmers.models import Swimmer

    keep_votes = 0
    flip_votes = 0
    checked = 0
    seen = set()
    for name, birth_year in names_and_years:
        toks = _name_tokens(name)
        if len(toks) < 2:
            continue
        key = (frozenset(toks), birth_year or 0)
        if key in seen:
            continue
        seen.add(key)
        # Narrow the candidate set by requiring every token to appear in the
        # stored name, then confirm an exact token-set match in Python.
        q = Swimmer.objects.filter(is_relay_team=False)
        for t in toks:
            q = q.filter(name__icontains=t)
        for prof in q[:8]:
            p_toks = _name_tokens(prof.name)
            if set(p_toks) != set(toks):
                continue
            if birth_year and prof.birth_year and prof.birth_year != birth_year:
                continue
            if toks[0] == p_toks[0]:
                keep_votes += 1
            elif toks[0] == p_toks[-1]:
                flip_votes += 1
            else:
                continue
            break  # one reference vote per distinct meet name
        checked += 1
        # Enough evidence to be confident — stop querying.
        if keep_votes + flip_votes >= 8:
            break
        if checked >= 80:
            break

    if flip_votes == 0 and keep_votes == 0:
        return None
    if flip_votes > keep_votes and flip_votes >= 2:
        return 'flip'
    return 'keep'


def _flip_name_by_case(name):
    """Swap surname and given name using the UPPERCASE convention.

    Swimming results use ALL-CAPS for surnames:
      "MOHAMADY Mohamed"       → "Mohamed MOHAMADY"
      "SRISA - ARD Jenjira"    → "Jenjira SRISA - ARD"
      "Mohamed MOHAMADY"       → already correct, returned as-is

    When the name has no case distinction (all caps or all title), falls
    back to moving the first token to the end (legacy behavior).
    """
    words = (name or '').strip().split()
    if len(words) < 2:
        return name

    upper_words = [w for w in words if w.isupper() and len(w) > 1]
    other_words = [w for w in words if not _is_surname_token(w)]

    if not upper_words or not other_words:
        return normalize_swimmer_name(' '.join(words[1:] + words[:1]))

    # Use _ensure_given_surname_order which handles connectors like "-"
    result = _ensure_given_surname_order(name)
    if result != name:
        return result
    return normalize_swimmer_name(name)


def detect_and_fix_name_order(preview_data):
    """Smart name-order detection run once after parsing, before the user sees
    the preview.

    Primary rule (Arab-reference): match meet names to existing swimmer
    profiles and flip the whole meet if the profiles say the order is reversed
    (see decide_meet_name_flip).

    Fallback: when no existing profile matches (a meet with no already-known
    swimmer), fall back to the old all-caps flipped-string heuristic so brand
    new datasets still get a best-effort correction.
    """
    from swimmers.models import Swimmer
    results = []
    for ev in preview_data.get('events', []):
        results.extend(ev.get('results', []))
    if not results:
        return preview_data

    names_and_years = [
        (r.get('swimmer_name', ''), r.get('birth_year'))
        for r in results if r.get('swimmer_name')
    ]
    decision = decide_meet_name_flip(names_and_years)

    if decision == 'flip':
        # Reference profiles say this meet is surname-first — use the
        # uppercase convention to identify surname vs given-name tokens
        # and swap them to "Given SURNAME" order.
        for ev in preview_data.get('events', []):
            for r in ev.get('results', []):
                if r.get('is_relay'):
                    continue
                r['swimmer_name'] = _flip_name_by_case(
                    r.get('swimmer_name', ''))
        return preview_data
    if decision == 'keep':
        # Reference profiles confirm the order is already correct.
        return preview_data

    # --- Fallback: no existing profile matched (brand new dataset) ---
    # Collect names that are all-caps (ambiguous order)
    ambiguous = []
    for r in results:
        name = r.get('swimmer_name', '')
        if not name:
            continue
        words = name.split()
        if len(words) >= 2 and all(w == w.upper() for w in words if any(c.isalpha() for c in w)):
            ambiguous.append(name)

    if not ambiguous:
        return preview_data

    # Sample up to 30 ambiguous names — check if original or flipped matches more DB swimmers
    sample = list(set(ambiguous))[:30]
    original_hits = 0
    flipped_hits = 0
    for name in sample:
        words = name.split()
        flipped = ' '.join(words[1:] + words[:1])  # move first word to end
        if Swimmer.objects.filter(name__iexact=name, is_relay_team=False).exists():
            original_hits += 1
        if Swimmer.objects.filter(name__iexact=flipped, is_relay_team=False).exists():
            flipped_hits += 1

    if flipped_hits > original_hits and flipped_hits >= 2:
        # Flip all ambiguous names (all-caps multi-word)
        for ev in preview_data.get('events', []):
            for r in ev.get('results', []):
                name = r.get('swimmer_name', '')
                words = name.split()
                if len(words) >= 2 and all(w == w.upper() for w in words if any(c.isalpha() for c in w)):
                    r['swimmer_name'] = ' '.join(words[1:] + words[:1])

    return preview_data


def normalize_club_name(text):
    """Normalize a club/team name: clean whitespace, keep original casing.

    Club names must NOT be title-cased — many are acronyms or official
    all-caps names ('MC ALGER', 'ASPTT', 'CN Marseille'). Re-casing them
    created duplicate-looking clubs ('Mc Alger' vs 'MC ALGER'); matching
    is already case-insensitive (normalize_team_key / __iexact), so the
    original casing is safe to keep.
    """
    if not text or not isinstance(text, str):
        return text or ''
    return re.sub(r'\s+', ' ', text).strip()


def normalize_name(text):
    """Normalize text to title case for consistency.
    Handles ALL CAPS, all lower, and mixed cases.
    Preserves Roman numerals (II, III, IV, etc.) and common abbreviations.
    """
    if not text or not isinstance(text, str):
        return text or ''
    text = text.strip()
    if not text:
        return ''
    # Convert to title case
    result = text.title()
    # Fix common patterns that title() breaks:
    # Ordinals: "12Th" -> "12th", "1St" -> "1st", "3Rd" -> "3rd"
    result = re.sub(r'(\d)(St|Nd|Rd|Th)\b',
                    lambda m: m.group(1) + m.group(2).lower(), result)
    # Acronyms title() lower-cases ("GCC" -> "Gcc"); restore the common
    # swimming ones that appear in meet names.
    for acro in ('GCC', 'UAE', 'KSA', 'FINA', 'MENA', 'CANA'):
        result = re.sub(r'\b' + acro.title() + r'\b', acro, result)
    # Roman numerals
    for roman in ('Ii', 'Iii', 'Iv', 'Vi', 'Vii', 'Viii', 'Ix', 'Xi', 'Xii', 'Xiii', 'Xiv', 'Xv'):
        result = re.sub(r'\b' + roman + r'\b', roman.upper(), result)
    # Fix apostrophes (D'Alger -> D'Alger is fine, but d'Alger)
    result = re.sub(r"\b([A-Z])'([a-z])", lambda m: m.group(1) + "'" + m.group(2).upper(), result)
    # Fix "Mc" and "Al " prefixes
    result = re.sub(r'\bMc([a-z])', lambda m: 'Mc' + m.group(1).upper(), result)
    result = re.sub(r'\bAl ([a-z])', lambda m: 'Al ' + m.group(1).upper(), result)
    # Clean up extra whitespace
    result = re.sub(r'\s+', ' ', result).strip()
    return result


def _detect_country_from_meet(meet_name, location=''):
    """Detect the country from meet name and location text."""
    text = f'{meet_name} {location}'.lower()
    for keyword, code in MEET_COUNTRY_KEYWORDS.items():
        if keyword in text:
            return resolve_country(code)
    return None


def parse_file(file_path=None, uploaded_file=None, repair_index=None):
    """
    Step 1: Parse a file and return structured preview data.
    Returns a single preview dict, or a list of preview dicts for
    multi-meet Excel files.

    `repair_index` (egypt_names.NameRepairIndex, optional): full names
    extracted from the meet's companion PDFs, used to expand Hy-Tek
    15-char truncated Excel names before the preview is built.
    """
    if uploaded_file:
        parsed = detect_and_parse_upload(uploaded_file)
    elif file_path:
        parsed = detect_and_parse(file_path)
    else:
        raise ValueError('Must provide file_path or uploaded_file')

    meets = parsed if isinstance(parsed, list) else [parsed]
    if repair_index is not None and len(repair_index):
        for m in meets:
            repair_parsed_names(m, repair_index)

    if isinstance(parsed, list):
        return [_build_preview(m) for m in parsed]
    return _build_preview(parsed)


def repair_parsed_names(parsed_meet, repair_index):
    """Expand truncated swimmer names in a ParsedMeet in place.

    Uses a NameRepairIndex built from the meet's companion PDFs.  Only
    individual results whose name could be a Hy-Tek 15-char truncation
    are touched; ambiguous or unknown names are left as-is (never
    guessed).  Stats are stored on the meet as `_name_repair` so
    _build_preview can surface them in the upload response.
    """
    from .egypt_names import is_truncated_length
    stats = {'checked': 0, 'repaired': 0, 'ambiguous': 0, 'no_match': 0}
    memo = {}
    for ev in parsed_meet.events:
        low = ev.event_name.lower()
        if 'relay' in low or '4x' in low or '4×' in low:
            continue
        for r in ev.results:
            name = (r.swimmer_name or '').strip()
            if not name or not is_truncated_length(name):
                continue
            stats['checked'] += 1
            key = (name, r.age, r.club)
            if key not in memo:
                memo[key] = repair_index.repair(name, age=r.age, team=r.club)
            full, reason = memo[key]
            if full:
                r.swimmer_name = full
                stats['repaired'] += 1
            else:
                stats[reason] += 1
    parsed_meet._name_repair = stats
    return stats


# Latin letters that NFKD does not decompose to an ASCII base + combining
# mark, so they must be folded explicitly (Slovak/Croatian/Polish/Nordic).
_ASCII_FOLD = str.maketrans({
    'Đ': 'D', 'Ð': 'D', 'Ł': 'L', 'Ø': 'O', 'Þ': 'TH', 'ß': 'SS', 'Æ': 'AE',
    'Œ': 'OE', 'Ħ': 'H', 'Ŀ': 'L',
})


def _letters_key(name):
    """Uppercase ASCII letters/digits only, diacritics folded, spaces and
    punctuation dropped.

    Folding matters because relay rows in some Splash exports print the club
    both accented and stripped ('ŠKP Košice' vs 'SKP Kosice'); without folding
    they key apart (the caron-bearing letters are dropped entirely, giving
    'KPKOICE' vs 'SKPKOSICE') and the club's medals split across two records.
    """
    import unicodedata
    folded = unicodedata.normalize('NFKD', (name or '').upper())
    folded = ''.join(c for c in folded if not unicodedata.combining(c))
    folded = folded.translate(_ASCII_FOLD)
    return re.sub(r'[^A-Z0-9]', '', folded)


def _edit_distance_le_1(a, b):
    """True when a and b differ by at most one insert/delete/substitute."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la > lb:
        a, b, la, lb = b, a, lb, la
    # a is the shorter (or equal) string
    i = j = edits = 0
    while i < la and j < lb:
        if a[i] == b[j]:
            i += 1
            j += 1
            continue
        edits += 1
        if edits > 1:
            return False
        if la == lb:
            i += 1  # substitution
        j += 1      # insertion in b
    edits += (la - i) + (lb - j)
    return edits <= 1


def canonicalize_parsed_clubs(parsed_meet):
    """Collapse club-name variants corrupted by PDF text overlap.

    Some PDFs (e.g. FFN) render record markers ('R', floating 'l'/'s'/'u')
    on top of the results line, so extraction yields variants like
    'RSTADE OLYMPIQUE CHAMBÉRY', 'STADE OLYMP IQUE CHAMBÉRY' or
    'OLYMPICs NICE NATATION' next to the real club. Each variant would
    become its own club/team. Merge them into the most frequent spelling:
    exact matches once spaces/punctuation are dropped, plus rare variants
    (≤2 results) one edit away from a clearly more frequent club.
    """
    from collections import Counter
    counts = Counter()
    for ev in parsed_meet.events:
        for r in ev.results:
            c = (r.club or '').strip()
            if c:
                counts[c] += 1
    if len(counts) < 2:
        return {}

    # Most frequent spelling per letters-only key
    by_key = {}
    for name, n in counts.items():
        k = _letters_key(name)
        if k and (k not in by_key or counts[by_key[k]] < n):
            by_key[k] = name

    mapping = {}
    for name, n in counts.items():
        k = _letters_key(name)
        canon = by_key.get(k)
        if canon and canon != name:
            mapping[name] = canon
            continue
        if n > 2:
            continue
        # Rare variant: absorb into a much more frequent near-identical club
        best = None
        for other, m in counts.items():
            if other == name or m < max(3, n * 3):
                continue
            ko = _letters_key(other)
            if _edit_distance_le_1(k, ko) and (best is None or m > counts[best]):
                best = other
        if best:
            mapping[name] = best

    if mapping:
        for ev in parsed_meet.events:
            for r in ev.results:
                c = (r.club or '').strip()
                if c in mapping:
                    r.club = mapping[c]
    return mapping


def _build_preview(parsed_meet):
    """Convert ParsedMeet to a JSON-serializable preview dict."""
    canonicalize_parsed_clubs(parsed_meet)
    events = []
    all_swimmers = {}  # unique swimmers by normalized name

    # Detect country from meet info
    inferred_country = _detect_country_from_meet(
        parsed_meet.meet_name, parsed_meet.location
    )
    inferred_country_code = inferred_country.code if inferred_country else ''

    # Detect international meet: majority of results carry nationality codes
    # from the parser. In domestic meets, clubs should stay as clubs — their
    # abbreviations (e.g. "EST") may collide with country codes.
    all_results = [r for ev in parsed_meet.events for r in ev.results]
    has_nat_count = sum(1 for r in all_results if r.nationality_code)
    is_international = has_nat_count > len(all_results) * 0.5

    # Fallback: some HyTek PDFs put full country names in the Team/club
    # column but never set nationality_code. If most clubs resolve as
    # countries, this is an international meet. Only consider clubs longer
    # than 3 chars to avoid IOC-code collisions with domestic club
    # abbreviations (e.g. "COL" the club vs Colombia the country).
    if not is_international and all_results:
        club_resolves = sum(
            1 for r in all_results
            if r.club and len(r.club) > 3 and resolve_country(r.club)
        )
        if club_resolves > len(all_results) * 0.5:
            is_international = True

    # Determine meet year for birth_year calculation from age
    meet_year = 0
    if parsed_meet.date_text:
        m = re.search(r'(\d{4})', parsed_meet.date_text)
        if m:
            meet_year = int(m.group(1))
    if not meet_year:
        meet_year = date.today().year

    for event in parsed_meet.events:
        from .parsers.base import is_relay_event
        is_relay = getattr(event, 'is_relay', False) or is_relay_event(event.event_name)

        event_data = {
            'event_name': event.event_name,
            'distance': event.distance,
            'stroke': event.stroke,
            'gender': event.gender,
            'round_type': event.round_type,
            'age_group': event.age_group,
            'is_relay': is_relay,
            # Session date (YYYY-MM-DD) when the source file schedules the
            # event on a specific day — powers program auto-extraction.
            'session_date': getattr(event, 'date_text', '') or '',
            # 1-based meet day for sources that group events by day number
            # without printing absolute dates (e.g. AP Race books).
            'session_day': getattr(event, 'day', 0) or 0,
            'results': [],
        }

        for r in event.results:
            # DQ/DNS/DNF swimmers must never carry a time — some parsers
            # accidentally pick up the Seed Time column when the Finals
            # Time is a status word (XDQ, NS). Zero it out as a safety net.
            # The row itself is KEPT: status swims are imported and shown
            # as-is (DQ/DNS/DNF tag) — they just never rank or medal.
            if r.status not in ('OK', 'HC', 'TLD'):
                r.time_text = ''
                r.time_centiseconds = 0
            elif r.time_centiseconds <= 0:
                continue

            # STRICT nationality rule: a swimmer's nationality is only ever
            # taken from what the file states CLEARLY — an explicit code/name
            # in the nationality column, or a Team/club column that IS a
            # country (national-team meets). We never guess from the meet's
            # host country. Code-less swimmers are left blank here; matched
            # swimmers keep whatever nationality their DB profile already has.
            # club→country is only tried in international meets (most results
            # already carry a code); in domestic meets, club abbreviations
            # like "EST" collide with country codes (Estonia).
            nat_code = r.nationality_code
            club_is_country = False
            nat_inferred = False
            if not nat_code and r.club and is_international and len(r.club) > 3:
                club_country = resolve_country(r.club)
                if club_country:
                    nat_code = club_country.code
                    club_is_country = True

            # Compute birth_year and age from each other when one is missing
            birth_year = r.birth_year
            age = r.age
            if not birth_year and age:
                birth_year = meet_year - age
            elif birth_year and not age:
                age = meet_year - birth_year

            # Always calculate FINA points from World Aquatics base times
            gender_for_event = r.gender or event.gender
            fina_points = 0
            if r.time_centiseconds > 0:
                from .points import calculate_points
                fina_points = calculate_points(
                    r.time_centiseconds,
                    event.event_name,
                    gender_for_event,
                    parsed_meet.pool,
                )

            display_name = r.swimmer_name
            if is_relay:
                from teams.utils import clean_relay_team_name
                display_name = clean_relay_team_name(r.swimmer_name)

            result_data = {
                'swimmer_name': display_name,
                'time_text': r.time_text,
                'time_centiseconds': r.time_centiseconds,
                'rank': r.rank,
                'birth_year': birth_year,
                'age': age,
                # Raw source values (before age↔birth_year cross-fill), so
                # confirm_import can recompute against the *confirmed* meet
                # date rather than the preview's meet_year, which defaults to
                # the current year when the file carried no date.
                'src_birth_year': r.birth_year,
                'src_age': r.age,
                'date_of_birth': getattr(r, 'date_of_birth', '') or '',
                'nationality_code': nat_code,
                'nationality_inferred': nat_inferred,
                'club': '' if club_is_country else r.club,
                'team_override': r.club if club_is_country else '',
                'fina_points': fina_points,
                'gender': gender_for_event,
                'is_relay': is_relay,
                'category': event.age_group or '',
                'status': r.status,
            }
            if r.split_times:
                result_data['split_times'] = r.split_times
            if getattr(r, 'relay_leg_orders', None):
                result_data['relay_leg_orders'] = r.relay_leg_orders
            if getattr(r, 'reaction_time', ''):
                result_data['reaction_time'] = r.reaction_time
            event_data['results'].append(result_data)

            # Track unique swimmers (skip relay team names)
            if not is_relay:
                key = r.swimmer_name.upper()
                if key not in all_swimmers:
                    all_swimmers[key] = {
                        'name': r.swimmer_name,
                        'birth_year': birth_year,
                        'date_of_birth': result_data['date_of_birth'],
                        'nationality_code': nat_code,
                        'gender': r.gender or event.gender,
                        'club': r.club,
                        'age': r.age,
                        'results_count': 0,
                    }
                elif result_data['date_of_birth'] and not all_swimmers[key].get('date_of_birth'):
                    all_swimmers[key]['date_of_birth'] = result_data['date_of_birth']
                # First row the swimmer appears on in the SOURCE FILE (global
                # across a multi-meet Excel) — lets the special pick-list
                # mirror the file's order after the per-meet split.
                so = getattr(r, 'source_order', None)
                if so is not None:
                    cur = all_swimmers[key].get('source_order')
                    if cur is None or so < cur:
                        all_swimmers[key]['source_order'] = so
                all_swimmers[key]['results_count'] += 1

        if event_data['results']:
            events.append(event_data)

    # Extra metadata from Excel files
    excel_meet_country = getattr(parsed_meet, '_excel_meet_country', '')
    excel_classification = getattr(parsed_meet, '_excel_classification', '')
    excel_sub_classification = getattr(parsed_meet, '_excel_sub_classification', '')

    # If no inferred country from meet name, try the Excel meet country column
    if not inferred_country_code and excel_meet_country:
        ec = _detect_country_from_meet(excel_meet_country)
        if ec:
            inferred_country_code = ec.code

    # Program summary: which events run on which day/session, extracted
    # from per-event session dates in the source file (when present).
    # Shown in the import wizard so the admin can QA it before confirm.
    program = []
    prog_seen = set()
    for event_data in events:
        sd = event_data.get('session_date')
        sday = event_data.get('session_day') or 0
        if not sd and not sday:
            continue
        session = ROUND_TO_SESSION.get(event_data.get('round_type') or '', '')
        ag = event_data.get('age_group') or ''
        if _is_open_category(ag):
            ag = ''
        key = (sd, sday, event_data['event_name'], event_data['gender'],
               session, ag)
        if key in prog_seen:
            continue
        prog_seen.add(key)
        program.append({
            'date': sd or '',
            'day': sday,
            'event_name': event_data['event_name'],
            'gender': event_data['gender'],
            'session': session,
            'age_category': ag,
        })
    program.sort(key=lambda p: (p['date'] or f'~{p["day"]:02d}',))

    preview = {
        'meet': {
            'name': parsed_meet.meet_name,
            'location': parsed_meet.location,
            'date': parsed_meet.date_text,
            'date_end': getattr(parsed_meet, 'date_end', ''),
            'pool': parsed_meet.pool,
            'format': parsed_meet.source_format,
            'inferred_country': inferred_country_code,
            'classification': excel_classification,
            'sub_classification': excel_sub_classification,
            'has_open_results': getattr(parsed_meet, '_has_open_results', False),
            'is_international': is_international,
        },
        'stats': {
            'total_events': len(events),
            'total_results': sum(len(e['results']) for e in events),
            'total_swimmers': len(all_swimmers),
        },
        'events': events,
        'swimmers': list(all_swimmers.values()),
        'program': program,
        'name_repair': getattr(parsed_meet, '_name_repair', None),
    }
    # Smart name-order detection: if the parser left all-caps names
    # ambiguous, compare against the DB to decide whether to flip.
    # STRICT RULE: Excel imports have exact names — never touch them.
    if parsed_meet.source_format == 'excel':
        return preview
    return detect_and_fix_name_order(preview)


# Parsed round_type -> ProgramItem.session value
ROUND_TO_SESSION = {
    'Heats': 'HEATS',
    'Prelims': 'HEATS',
    'Finals': 'FINALS',
    'Consolation': 'FINALS',
    'Final C': 'FINALS',
    'Final D': 'FINALS',
    'Semifinals': 'SEMIS',
    'Semis': 'SEMIS',
    'Swim-off': 'FINALS',
}


# All codes (DB, IOC, ISO, legacy) that identify an Arab country.
# Keep in sync with matcher.COUNTRY_CODE_ALIASES.
ARAB_COUNTRY_CODES = {
    'ALG', 'DZA', 'BHR', 'BRN', 'BAH', 'COM', 'DJI', 'EGY', 'UAR',
    'IRQ', 'JOR', 'KWT', 'KUW', 'LBN', 'LIB', 'LBY', 'LBA',
    'MTN', 'MRT', 'MAR', 'MOR', 'OMA', 'OMN', 'PLE', 'PAL', 'PSE',
    'QAT', 'KSA', 'SAU', 'SOM', 'SUD', 'SDN', 'SYR', 'TUN',
    'UAE', 'ARE', 'YEM',
    'YAR', 'YMD',  # historical North/South Yemen (old-meet imports)
}


def match_swimmers_preview(preview_data, include_all=False):
    """
    Step 2: Match extracted swimmers against database.
    Returns enriched preview with match suggestions.
    Only shows Arab nationality swimmers for matching — other swimmers'
    results are kept but they don't need accounts created.

    include_all: for "Upload Special", list EVERY parsed swimmer (including
    non-Arab nationalities) so the admin can hand-pick any of them to keep.
    """
    swimmers = preview_data.get('swimmers', [])
    matched = []

    from .parsers.base import ParsedResult

    for s in swimmers:
        # Skip non-Arab swimmers in matching (their results are still imported)
        nat_code = s.get('nationality_code', '').upper()
        if not include_all and nat_code and nat_code not in ARAB_COUNTRY_CODES:
            continue
        # Create a minimal ParsedResult for matching
        pr = ParsedResult(
            swimmer_name=s['name'],
            time_text='',
            birth_year=s.get('birth_year', 0),
            nationality_code=s.get('nationality_code', ''),
            age=s.get('age', 0),
            club=s.get('club', '') or '',
            gender=s.get('gender', '') or '',
        )

        swimmer, confidence, match_type = find_matching_swimmer(pr, threshold=92)

        match_info = {
            'parsed_name': s['name'],
            'birth_year': s.get('birth_year', 0),
            'date_of_birth': s.get('date_of_birth', ''),
            'nationality_code': s.get('nationality_code', ''),
            'gender': s.get('gender', ''),
            'club': s.get('club', ''),
            'results_count': s.get('results_count', 0),
            'source_order': s.get('source_order'),
            'match_type': match_type,
            'confidence': confidence,
            'matched_swimmer': None,
        }

        if swimmer:
            match_info['matched_swimmer'] = {
                'id': swimmer.id,
                'name': swimmer.name,
                'nationality': swimmer.nationality.name if swimmer.nationality else '',
                'date_of_birth': str(swimmer.date_of_birth) if swimmer.date_of_birth else '',
                'sex': swimmer.sex,
            }

        matched.append(match_info)

    # Sort: new swimmers first, then by confidence ascending (least confident
    # matches need review). "Upload Special" (include_all) mirrors the source
    # file instead: by first row each swimmer appears on when the parser
    # recorded it, falling back to parse (first-appearance) order.
    if include_all:
        matched.sort(key=lambda x: x['source_order'] if x.get('source_order') is not None else float('inf'))
    else:
        matched.sort(key=lambda x: (x['match_type'] != 'new', x['confidence']))

    return matched


@transaction.atomic
def impossible_time(time_cs, distance_m):
    """True when a time is faster than any swimmer has ever moved: more
    than 2.6 m/s averaged over the race (the 50 m freestyle world record is
    about 2.4 m/s). `distance_m` is the whole race, relays included."""
    try:
        distance_m = int(distance_m or 0)
    except (TypeError, ValueError):
        return False
    if distance_m <= 0 or time_cs <= 0:
        return False
    return time_cs < distance_m * 100 / 2.6


def _find_same_meet(meet_name, champ_date, pool, country):
    """Find an existing championship that is the same physical meet.

    Same country + pool, near-identical name, and dates at most 45 days
    apart. Keeps annual editions separate (a year apart) while merging
    multi-file releases of one championship.
    """
    from thefuzz import fuzz
    meet_name = normalize_name(meet_name or '').strip()
    if not meet_name or not champ_date or not country:
        return None
    window = timedelta(days=45)
    candidates = (Championship.objects
                  .filter(country=country, pool=pool,
                          date__gte=champ_date - window,
                          date__lte=champ_date + window))
    for champ in candidates:
        if fuzz.token_sort_ratio(meet_name.upper(), champ.name.upper()) >= 90:
            return champ
    return None


def _find_calendar_placeholder(meet_name, champ_date):
    """A meet added from the Calendar before it started is an empty
    placeholder waiting for its results. When a file for the same meet is
    imported, the results belong on that placeholder — not on a second meet
    with a slightly different name ("5th Arab Aquatics Championships" on the
    calendar, "... 2026" in the file), which is how one championship ended up
    listed twice.

    Only an EMPTY calendar-only meet whose dates cover the file's date and
    whose name is the same once years are ignored qualifies; exactly one such
    meet must exist."""
    import re as _re
    from thefuzz import fuzz
    from django.db.models import Q

    def key(text):
        text = _re.sub(r'\b(19|20)\d{2}\b', ' ', normalize_name(text or ''))
        return _re.sub(r'\s+', ' ', text).strip().upper()

    wanted = key(meet_name)
    if not wanted or not champ_date:
        return None
    pad = timedelta(days=1)
    qs = (Championship.objects.filter(is_calendar_only=True, results__isnull=True)
          .filter(Q(date__lte=champ_date + pad),
                  Q(end_date__gte=champ_date - pad) | Q(end_date__isnull=True, date__gte=champ_date - pad))
          .distinct())
    hits = [c for c in qs if fuzz.token_sort_ratio(wanted, key(c.name)) >= 92]
    return hits[0] if len(hits) == 1 else None


def _extend_meet_dates(championship, new_date, new_end_date=None):
    """Widen the championship's date range to cover a newly imported file."""
    changed = []
    if new_date and championship.date and new_date < championship.date:
        championship.date = new_date
        changed.append('date')
    last = new_end_date or new_date
    current_end = championship.end_date or championship.date
    if last and current_end and last > current_end:
        championship.end_date = last
        changed.append('end_date')
    if changed:
        championship.save(update_fields=changed)


@transaction.atomic
def confirm_import(preview_data, swimmer_decisions, championship_id=None, championship_details=None,
                   progress_cb=None, special=False, unpublished=False):
    """
    Step 3: Confirm and save the imported data.

    Args:
        preview_data: The preview from parse_file()
        swimmer_decisions: Dict mapping parsed_name -> {
            'action': 'match' | 'create' | 'skip',
            'swimmer_id': int (for 'match'),
        }
        championship_id: Existing championship to add results to (optional)
        championship_details: Dict from the user-editable form with:
            name, country, pool, date, end_date, location,
            classification_category, classification, sub_classification
        progress_cb: Optional callable(text) invoked with human-readable
            progress ("12000 / 66869 results…"). Called from inside the
            import transaction — it must not write through this thread's
            DB connection (background jobs copy the text to a shared dict
            that a separate thread persists).
        special: "Upload Special" mode. The meet is created normally but
            ONLY the explicitly-selected athletes are kept — every swimmer
            not named in swimmer_decisions defaults to 'skip' (instead of
            'auto'), and relay results are dropped entirely (a relay is a
            team, not a selectable individual athlete). Used for very old
            meets where only a handful of Arab swimmers are worth keeping.
        unpublished: "Upload Special Excel" mode. Newly created meets are
            saved with is_published=False, so their swims feed swimmer
            profiles and stats but the meets stay out of the championships
            list and calendar. Used to attach past swims to athletes without
            publishing the meet itself.

    Returns: Summary of what was saved.
    """
    from .matcher import invalidate_norm_cache
    invalidate_norm_cache()

    def _progress(text):
        if progress_cb:
            try:
                progress_cb(text)
            except Exception:
                pass

    meet_info = preview_data['meet']
    is_excel_format = meet_info.get('format') == 'excel'

    # Resolve the country for swimmers fallback
    meet_country = None
    if championship_details and championship_details.get('country'):
        try:
            meet_country = Country.objects.get(id=int(championship_details['country']))
        except (Country.DoesNotExist, ValueError):
            pass
    if not meet_country:
        meet_country = _detect_country_from_meet(
            meet_info.get('name', ''), meet_info.get('location', '')
        )
    # Swimmer-centric imports (Upload Special / Special Excel): a meet's flag
    # must reflect WHERE it was held. Guessing from swimmer nationalities
    # would stamp the athlete's own flag on every meet in the workbook
    # (user rule 2026-11-04), so the country stays blank until the file's
    # Meet Country column, the meet name/location, or the admin states it.
    if not meet_country and not (special or unpublished):
        meet_country = _most_common_country(preview_data)
        if not meet_country:
            meet_country = Country.objects.first()

    # STRICT nationality rule: never guess an athlete's nationality from the
    # meet's host country. A nationality is only set when the file states it
    # clearly (explicit code/name or a country-like Team/club column);
    # otherwise new swimmers are left blank and matched swimmers keep the
    # nationality already on their DB profile.
    swimmer_fallback = None
    _egypt_meet = bool(meet_country and getattr(meet_country, 'code', '') == 'EGY')

    # Get or create championship
    championship_created_now = False
    if championship_id:
        championship = Championship.objects.get(id=championship_id)
        if championship.is_calendar_only:
            # Real results are being imported: promote from calendar-only to a
            # published public meet (calendar meets start unpublished, so we
            # must publish here or the meet vanishes from the list/live view).
            championship.is_calendar_only = False
            championship.is_published = True
            championship.save(update_fields=['is_calendar_only', 'is_published'])
    elif (not is_excel_format) and (existing := _find_same_meet(
            (championship_details or {}).get('name') or meet_info.get('name', ''),
            _parse_date((championship_details or {}).get('date') or meet_info.get('date', '')),
            (championship_details or {}).get('pool') or meet_info.get('pool', 'LCM'),
            meet_country)):
        # Federations often release the same championship as several files
        # (e.g. Tunisia: one per age category plus a "TC" overall version,
        # each stamped with a different session date). Attach to the
        # existing meet instead of creating a duplicate.
        #
        # NOT for Excel: a multi-meet Excel already splits every meet by
        # (name, city, date-cluster), so each confirmed meet is distinct.
        # Fuzzy name-merging there collapses separate same-named meets in
        # different cities (Saudi "Regional Championship" in Al-Ahsa vs
        # Riyadh) into one. Excel grouping is authoritative — never merge.
        championship = existing
        _extend_meet_dates(
            championship,
            _parse_date((championship_details or {}).get('date') or meet_info.get('date', '')),
            _parse_date((championship_details or {}).get('end_date') or '') if (championship_details or {}).get('end_date') else None,
        )
        if championship.is_calendar_only:
            championship.is_calendar_only = False
            championship.is_published = True
            championship.save(update_fields=['is_calendar_only', 'is_published'])
    elif (existing := _find_calendar_placeholder(
            (championship_details or {}).get('name') or meet_info.get('name', ''),
            _parse_date((championship_details or {}).get('date') or meet_info.get('date', '')))):
        # The meet is already on the calendar, empty, waiting for results:
        # fill it instead of creating a second copy. (Excel imports never
        # fuzzy-merge into meets that HAVE results — see above — but an empty
        # calendar placeholder with the same name and dates is the same meet.)
        championship = existing
        championship.is_calendar_only = False
        championship.is_published = True
        championship.save(update_fields=['is_calendar_only', 'is_published'])
    elif championship_details:
        # Use user-provided details from the form
        champ_date = _parse_date(championship_details.get('date', ''))
        champ_kwargs = {
            'name': normalize_name(championship_details.get('name') or meet_info.get('name', 'Imported Meet')),
            'date': champ_date,
            'pool': championship_details.get('pool') or meet_info.get('pool', 'LCM'),
            'country': meet_country,
            'location': normalize_name(championship_details.get('location', '')),
        }
        # Optional end date
        end_date_str = championship_details.get('end_date', '')
        if end_date_str:
            champ_kwargs['end_date'] = _parse_date(end_date_str)
        # Optional classification fields (2 levels only). The admin's manual
        # form choice (an id) wins; otherwise fall back to the value parsed
        # from the Excel "Classification"/"Sub-Classification" columns (a
        # name) so it's applied automatically without manual entry.
        from championships.models import Classification, SubClassification
        cls_obj = None
        cls_id = championship_details.get('classification')
        if cls_id:
            champ_kwargs['classification_id'] = int(cls_id)
            cls_obj = Classification.objects.filter(id=int(cls_id)).first()
        elif meet_info.get('classification'):
            cls_name = meet_info['classification'].strip()
            if cls_name:
                cls_obj = (Classification.objects.filter(name__iexact=cls_name).first()
                           or Classification.objects.create(name=cls_name))
                champ_kwargs['classification_id'] = cls_obj.id

        sub_id = championship_details.get('sub_classification')
        if sub_id:
            champ_kwargs['sub_classification_id'] = int(sub_id)
        elif meet_info.get('sub_classification') and cls_obj:
            sub_name = meet_info['sub_classification'].strip()
            if sub_name:
                sub_obj = (SubClassification.objects.filter(
                    classification=cls_obj, name__iexact=sub_name).first()
                    or SubClassification.objects.create(
                        classification=cls_obj, name=sub_name))
                champ_kwargs['sub_classification_id'] = sub_obj.id
        # Regional zone — only when classification is Regional, the id is a
        # real zone, and it belongs to the meet's country (stale / cross-country
        # / malformed ids are ignored rather than crashing the import).
        zone_raw = str(championship_details.get('zone') or '').strip()
        if zone_raw.isdigit() and cls_obj and (cls_obj.name or '').strip().lower() == 'regional':
            from zones.models import Zone
            zone = Zone.objects.filter(pk=int(zone_raw), country=meet_country).first()
            if zone:
                champ_kwargs['zone_id'] = zone.id
        # Gender display mode
        gd = championship_details.get('gender_display', '')
        if gd:
            champ_kwargs['gender_display'] = gd
        cgm = championship_details.get('category_gender_map')
        if cgm and isinstance(cgm, dict):
            champ_kwargs['category_gender_map'] = cgm

        if unpublished:
            champ_kwargs['is_published'] = False

        # Re-importing the same special file must not duplicate its hidden
        # meets: reuse the existing unpublished meet with the same identity
        # (name+date+pool+location — distinct same-named meets differ by
        # city, which the multi-meet splitter keeps in location).
        existing_unpub = None
        if unpublished:
            existing_unpub = Championship.objects.filter(
                name__iexact=champ_kwargs['name'],
                date=champ_kwargs['date'],
                pool=champ_kwargs['pool'],
                location__iexact=champ_kwargs.get('location', '') or '',
                is_published=False,
            ).first()
        if existing_unpub:
            championship = existing_unpub
        else:
            championship = Championship.objects.create(**champ_kwargs)
            championship_created_now = True
    else:
        championship_date = _parse_date(meet_info.get('date', ''))
        pool = meet_info.get('pool', 'LCM')

        championship = Championship.objects.create(
            name=normalize_name(meet_info.get('name', 'Imported Meet')),
            date=championship_date,
            pool=pool,
            country=meet_country,
            location=normalize_name(meet_info.get('location', '')),
            is_published=not unpublished,
        )
        championship_created_now = True

    # The Excel "Classification"/"Sub-Classification" columns apply to every
    # import, also into a meet that already exists, but only where the meet
    # has none (a value chosen in the form or set by hand is never replaced).
    _fill_classification_from_file(championship, meet_info)

    # STRICT nationality rule: a swimmer's nationality comes from the file
    # (explicit code, or a Team/club column that IS a country). The ONE
    # fallback: a classification scheme that NAMES a country ("National" /
    # "Saudi Arabia") declares everyone's nationality. NEVER for meets
    # classified "Other" (2026-10-20): their sub-classification is just a
    # label ("Other"/"France" on French club meets) — resolving it stamped
    # the host country on code-less swimmers ("leave it empty mannnnn").
    is_international = meet_info.get('is_international', False)
    cls_label = (championship.classification.name
                 if championship.classification_id else '').strip().lower()
    if not is_international and cls_label and cls_label != 'other':
        classed_country = None
        for nm in (
            championship.sub_classification.name if championship.sub_classification_id else '',
            championship.classification.name if championship.classification_id else '',
        ):
            if nm:
                c = resolve_country(nm)
                if c:
                    classed_country = c
                    break
        if classed_country:
            swimmer_fallback = classed_country

    # The source published an open classification alongside age groups
    # (Egyptian Hy-Tek 'Event 1O' duplicates, dropped at parse time):
    # award open-podium medals on top of the per-category podiums.
    if meet_info.get('has_open_results') and not championship.has_open_podium:
        championship.has_open_podium = True
        championship.save(update_fields=['has_open_podium'])

    # Build event cache
    event_cache = {}
    for db_event in Event.objects.all():
        event_cache[db_event.name.upper()] = db_event

    # Process results
    created_swimmers = 0
    matched_swimmers = 0
    nationality_changes = 0
    skipped_swimmers = 0
    created_results = 0
    skipped_results = 0
    skipped_details = []

    # Map swimmer identities to Swimmer objects. Two athletes can share a
    # name within one meet (e.g. two "Youssef Trabelsi"s, one Cadet, one
    # Minime) — so the identity is name + birth year when known, otherwise
    # name + exclusive age band.
    from .matcher import category_band, bands_conflict, clubs_equivalent
    swimmer_map = {}
    name_bands = {}  # NAME -> {band: identity_key} for birth-year-less rows
    # Result rows matched/updated/created during this run. Legacy merged
    # relay rows are updated in place — but never a row another squad
    # already claimed in this import.
    claimed_results = set()
    # Swimmers whose club field was already reconciled during this run
    club_synced = set()

    # "Upload Special": the hand-picked athletes (merge or create decisions),
    # uppercased — used to decide which relays deserve importing.
    special_selected_names = {
        n.strip().upper() for n, d in (swimmer_decisions or {}).items()
        if isinstance(d, dict) and d.get('action') in ('match', 'create')
    } if special else set()
    # File name -> matched DB swimmer id. Relay legs keep the FILE's verbatim
    # name, but a 'match' decision points at an existing profile whose name
    # can differ — tagging each leg with the swimmer_id lets the profile
    # surface the relay regardless of name spelling. 'create' athletes get a
    # profile named exactly like the file, so name matching covers them.
    special_leg_ids = {
        n.strip().upper(): d['swimmer_id']
        for n, d in (swimmer_decisions or {}).items()
        if isinstance(d, dict) and d.get('action') == 'match' and d.get('swimmer_id')
    } if special else {}

    year_clubs = {}  # (NAME, 'Y', year) -> first club seen for that identity

    def individual_key(name_upper, band, birth_year, club=''):
        if birth_year:
            base = (name_upper, 'Y', birth_year)
            club_norm = (club or '').strip().upper()
            first_club = year_clubs.setdefault(base, club_norm)
            # Fuzzy club comparison: PDF extraction glitches ("GRENOBLE
            # ALP'38" vs "GRENOBsLE ALP'38") must not split one athlete
            # into two identities.
            if club_norm and first_club and not clubs_equivalent(club_norm, first_club):
                # A team that IS a country ("TUNISIE") is a representation
                # label, not a club: the same athlete swims club events and
                # national-team events in one meet — never split on it.
                # (len > 3: short club abbreviations like "EST"/"COL"
                # collide with country codes — same guard as elsewhere.)
                if ((len(club_norm) > 3 and resolve_country(club_norm))
                        or (len(first_club) > 3 and resolve_country(first_club))):
                    return base
                # Same name AND same birth year but different club — two
                # different athletes (e.g. two "Mohamed Amine DRIDI"
                # b.2010, clubs CA and OLYMPICA).
                return (name_upper, 'Y', birth_year, club_norm)
            return base
        bands = name_bands.setdefault(name_upper, {})
        if band in bands:
            return bands[band]
        if band:
            # A broad-only identity (seen in Open/TC lists) is the same
            # person unless another exclusive band already claimed it.
            if set(bands) == {''}:
                bands[band] = bands['']
                return bands[band]
        else:
            # Broad category: reuse the known identity when unambiguous;
            # with several same-named athletes we can't tell — use the first.
            if bands:
                bands[''] = next(iter(bands.values()))
                return bands['']
        key = (name_upper, 'B', band)
        bands[band] = key
        return key

    total_planned = sum(len(ev.get('results', [])) for ev in preview_data['events'])
    processed = 0

    for event_data in preview_data['events']:
        processed += len(event_data.get('results', []))
        _progress(f'Saving results — {processed:,} / {total_planned:,}')
        # Find or create the event
        db_event = _find_event(event_data, event_cache)
        if not db_event:
            continue

        is_relay = event_data.get('is_relay', False)

        for result_data in event_data['results']:
            # Re-derive birth year/age against the confirmed meet date. The
            # preview may have used the current year (when the source had no
            # date and the user set it afterwards), which bakes a wrong birth
            # year from the swimmer's age. The championship date is truth: a
            # source birth year wins outright; otherwise age → birth year.
            if championship.date:
                champ_year = championship.date.year
                src_by = result_data.get('src_birth_year')
                src_age = result_data.get('src_age')
                if src_by:
                    result_data['birth_year'] = src_by
                    result_data['age'] = champ_year - src_by
                elif src_age:
                    result_data['birth_year'] = champ_year - src_age
                    result_data['age'] = src_age

            parsed_name = result_data['swimmer_name']
            if is_relay or result_data.get('is_relay', False):
                # Clean relay team names: strip squad numbers/letters,
                # "National Team" suffix, and region codes like "-AD"
                # so placeholder swimmers match existing teams consistently.
                from teams.utils import clean_relay_team_name, country_for_relay_team
                parsed_name = clean_relay_team_name(parsed_name)
                # National relay teams keep their country's proper name —
                # never source artifacts like "EGY EGY" or "Kuwait Swimming".
                team_country = country_for_relay_team(parsed_name)
                if team_country:
                    parsed_name = team_country.name
            squad_name = parsed_name.strip()
            name_upper = parsed_name.upper()

            relay_gender = result_data.get('gender', '') or event_data.get('gender', 'M') or 'M'
            relay_key = f"{name_upper}_{relay_gender}"

            # Non-Arab swimmers (region OTHER) are imported too — their
            # results appear in meets normally. Their swimmer rows exist
            # only to hold results and are hidden from the Swimmers section.

            if is_relay or result_data.get('is_relay', False):
                # "Upload Special": a relay is imported ONLY when one of the
                # hand-picked athletes swam a leg — it then shows on their
                # profile (first leg counts as an individual time). Relays
                # with no selected athlete stay out.
                if special:
                    legs_probe = _parse_relay_legs(
                        result_data.get('split_times', []) or [],
                        is_excel=is_excel_format)
                    if not any((leg.get('name') or '').strip().upper()
                               in special_selected_names for leg in legs_probe):
                        skipped_results += 1
                        continue
                # Guard: a relay "swimmer" is a team name. If parsing glitched
                # and the name is a time/number, skip instead of creating a
                # junk placeholder swimmer (which then becomes a junk Team).
                from teams.utils import is_valid_team_name
                if not is_valid_team_name(parsed_name):
                    skipped_results += 1
                    skipped_details.append({
                        'swimmer': parsed_name,
                        'event': event_data.get('event_name', ''),
                        'reason': 'Invalid relay team name (looks like a time/number)',
                    })
                    continue
                if relay_key not in swimmer_map:
                    # Try to find existing placeholder with matching sex
                    existing_placeholder = Swimmer.objects.filter(name__iexact=parsed_name, sex=relay_gender).first()
                    if existing_placeholder:
                        if not existing_placeholder.is_relay_team:
                            existing_placeholder.is_relay_team = True
                            existing_placeholder.save(update_fields=['is_relay_team'])
                        swimmer_map[relay_key] = existing_placeholder
                    else:
                        # Resolve nationality for the team
                        nationality = team_country
                        nat_code = result_data.get('nationality_code', '')
                        if not nationality and nat_code:
                            nationality = resolve_or_stub_country(nat_code)
                        if not nationality:
                            nationality = swimmer_fallback

                        swimmer_map[relay_key] = Swimmer.objects.create(
                            name=parsed_name if team_country else normalize_club_name(parsed_name),
                            date_of_birth=None,
                            birth_year=None,
                            nationality=nationality,
                            sex=relay_gender,
                            # Country teams are not clubs — leave club empty
                            club='' if team_country else normalize_club_name(parsed_name),
                            is_relay_team=True,
                        )
                        created_swimmers += 1
            else:
                # Individual: normal swimmer matching
                band = category_band(
                    result_data.get('category', '') or event_data.get('age_group', '') or '')
                ind_key = individual_key(
                    name_upper, band, result_data.get('birth_year', 0) or 0,
                    result_data.get('club', ''))
                if ind_key not in swimmer_map:
                    decision = swimmer_decisions.get(parsed_name, swimmer_decisions.get(name_upper, {}))
                    # "Upload Special": keep only explicitly-selected athletes
                    # — anyone not named in the decisions is skipped.
                    action = decision.get('action', 'skip' if special else 'auto')

                    # A multi-meet batch matches every meet's swimmers up front
                    # — before any meet is imported — so a shared athlete is
                    # auto-tagged "create" in each meet and, without re-matching
                    # at write time, each meet spawns a duplicate (the 200k+
                    # exact dupes admins saw). Route an *auto*-assigned "create"
                    # back through the matcher so siblings already imported are
                    # reused. A human's explicit "create" is still honored.
                    if action == 'create' and decision.get('auto'):
                        action = 'auto'

                    if action == 'skip':
                        swimmer_map[ind_key] = None
                        skipped_swimmers += 1
                    elif action == 'match' and decision.get('swimmer_id'):
                        swimmer_map[ind_key] = Swimmer.objects.get(id=decision['swimmer_id'])
                        matched_swimmers += 1
                        if _maybe_record_nationality_change(
                                swimmer_map[ind_key], result_data, championship,
                                swimmer_fallback):
                            nationality_changes += 1
                    elif action == 'create':
                        swimmer_map[ind_key] = _create_swimmer(
                            result_data, swimmer_fallback, is_excel_format,
                            egypt_format=_egypt_meet,
                            overrides=decision.get('overrides'))
                        created_swimmers += 1
                    else:
                        # Auto: try to match, create if new
                        from .parsers.base import ParsedResult as PR
                        pr = PR(
                            swimmer_name=parsed_name,
                            time_text='',
                            birth_year=result_data.get('birth_year', 0),
                            nationality_code=result_data.get('nationality_code', ''),
                            age=result_data.get('age', 0),
                            club=result_data.get('club', ''),
                            gender=result_data.get('gender', '') or '',
                        )
                        swimmer, conf, mtype = find_matching_swimmer(
                            pr, threshold=92, category=band,
                            meet_date=championship.date)
                        # Never reuse a swimmer another identity in this
                        # import already claimed under a conflicting band
                        # or a different explicit birth year (two same-named
                        # athletes, e.g. Lina MAHI 2006 and Lina MAHI 2007 —
                        # the matcher's ±1-year tolerance would merge them).
                        if swimmer is not None:
                            for other_key, other_sw in swimmer_map.items():
                                if (other_sw is not None and other_sw.id == swimmer.id
                                        and other_key[0] == name_upper and other_key != ind_key):
                                    if (other_key[1] == 'B'
                                            and bands_conflict(other_key[2], band)):
                                        swimmer = None
                                        break
                                    # Two 'Y' identities with the same name
                                    # are distinct athletes: either different
                                    # birth years, or same year but different
                                    # clubs (club-suffixed keys).
                                    if other_key[1] == 'Y' and ind_key[1] == 'Y':
                                        swimmer = None
                                        break
                        if swimmer:
                            swimmer_map[ind_key] = swimmer
                            matched_swimmers += 1
                            if _maybe_record_nationality_change(
                                    swimmer, result_data, championship,
                                    swimmer_fallback):
                                nationality_changes += 1
                        else:
                            swimmer_map[ind_key] = _create_swimmer(
                                result_data, swimmer_fallback, is_excel_format,
                                egypt_format=_egypt_meet,
                                overrides=decision.get('overrides'))
                            created_swimmers += 1

            lookup_key = relay_key if (is_relay or result_data.get('is_relay', False)) else ind_key
            swimmer = swimmer_map.get(lookup_key)
            if not swimmer:
                skipped_results += 1
                skipped_details.append({
                    'swimmer': parsed_name,
                    'event': event_data.get('event_name', ''),
                    'reason': 'Swimmer skipped by user',
                })
                continue

            # Self-heal swimmer sex from the event gender. Individual events
            # are single-sex, so the parsed gender is authoritative. A swimmer
            # first created (in an earlier, buggier import) with the wrong sex
            # would otherwise keep it forever — matching never re-checks sex —
            # and then vanish from the gendered results view. Correct it here
            # on re-import, but never override a hand-edited profile.
            if not (is_relay or result_data.get('is_relay', False)):
                true_sex = result_data.get('gender', '') or event_data.get('gender', '')
                if (true_sex in ('M', 'F') and swimmer.sex != true_sex
                        and not swimmer.manually_edited):
                    swimmer.sex = true_sex
                    swimmer.save(update_fields=['sex'])

            # Create result (skip duplicates). DQ/DNS/DNF rows legitimately
            # carry no time — they are stored (and displayed) as unranked
            # rows; a zero time on an OK row is a parse error and is skipped.
            time_cs = result_data['time_centiseconds']
            status = result_data.get('status', 'OK') or 'OK'
            is_status_row = status not in ('OK', 'HC', 'TLD')
            # A time no human can swim is a typing slip in the file ("2.16"
            # for a 200 m, meant 2:16.xx). Storing it would crown it as an Arab
            # record and rank it first everywhere — it is refused and listed
            # for the admin to correct instead.
            # the site's own event knows the whole race distance (relays included)
            ev_dist = getattr(db_event, 'distance', 0) or event_data.get('event_distance') or 0
            if time_cs > 0 and impossible_time(time_cs, ev_dist):
                from .parsers.base import format_centiseconds
                skipped_results += 1
                skipped_details.append({
                    'swimmer': parsed_name,
                    'event': event_data.get('event_name', ''),
                    'round': result_data.get('round_type', ''),
                    'reason': f'Impossible time {format_centiseconds(time_cs)} for {ev_dist} m — '
                              f'check the cell in the file (minutes typed as "2.16"?) and import it again',
                })
                continue
            if time_cs <= 0 and not is_status_row:
                skipped_results += 1
                skipped_details.append({
                    'swimmer': parsed_name,
                    'event': event_data.get('event_name', ''),
                    'reason': 'Invalid time',
                })
                continue

            # Compute age at competition. Most source books give only a birth
            # year (never a full date of birth), so fall back to birth_year
            # when neither an explicit age nor a full DOB is available —
            # otherwise the age column stays empty even though the year is known.
            # Backfill DOB on existing swimmer if they don't have one
            dob_str = result_data.get('date_of_birth', '')
            if dob_str and not swimmer.date_of_birth and not swimmer.manually_edited:
                try:
                    from datetime import date as _date
                    parts = dob_str.split('-')
                    swimmer.date_of_birth = _date(int(parts[0]), int(parts[1]), int(parts[2]))
                    if not swimmer.birth_year:
                        swimmer.birth_year = swimmer.date_of_birth.year
                    swimmer.save(update_fields=['date_of_birth', 'birth_year'])
                except (ValueError, IndexError):
                    pass

            age_at_comp = result_data.get('age', 0)
            if not age_at_comp and championship.date:
                if swimmer.date_of_birth:
                    age_at_comp = championship.date.year - swimmer.date_of_birth.year
                else:
                    by = swimmer.birth_year or result_data.get('birth_year')
                    if by:
                        age_at_comp = championship.date.year - by

            # Determine team
            if is_relay or result_data.get('is_relay', False):
                # Use original swimmer_name (e.g. "MC ALGER 2") as team, not
                # the cleaned parsed_name which has the squad number stripped.
                team = normalize_club_name(result_data['swimmer_name'])
            else:
                from teams.utils import strip_squad_number
                team_override = result_data.get('team_override', '')
                if team_override:
                    # International meet: club was a country name, used for
                    # nationality — still record it as the result's team.
                    team = normalize_club_name(team_override)
                else:
                    raw_club = strip_squad_number(result_data.get('club', '')).strip()
                    if raw_club.upper() == 'LP':
                        team = 'LP'
                    else:
                        team = normalize_club_name(raw_club)

            # Keep swimmer's club current: set it when blank, and update it
            # when this meet is the swimmer's most recent one (athletes have
            # a single current club — the one they last competed for).
            # team_override means the file's "club" was a country name
            # (national team at an international meet) — it is recorded as
            # the result's team but must never become the swimmer's club.
            if team and team != 'LP' and not (is_relay or result_data.get('is_relay', False)) \
                    and not result_data.get('team_override') \
                    and swimmer.id not in club_synced and not swimmer.manually_edited:
                from teams.utils import is_valid_team_name
                if is_valid_team_name(team):
                    new_club = normalize_club_name(team)
                    if not swimmer.club:
                        swimmer.club = new_club
                        swimmer.save(update_fields=['club'])
                    elif swimmer.club != new_club and championship.date:
                        latest = (Result.objects
                                  .filter(swimmer=swimmer, championship__date__isnull=False)
                                  .exclude(championship=championship)
                                  .order_by('-championship__date')
                                  .values_list('championship__date', flat=True)
                                  .first())
                        if not latest or championship.date >= latest:
                            swimmer.club = new_club
                            swimmer.save(update_fields=['club'])
                club_synced.add(swimmer.id)

            round_type = event_data.get('round_type', '') or ''
            category = result_data.get('category', '') or event_data.get('age_group', '') or ''
            if special:
                # Upload Special feeds swimmer profiles only — the source
                # files' age bands ("14-18") must never tag the event.
                category = ''

            if is_relay or result_data.get('is_relay', False):
                # A club can enter several squads in one relay event
                # ("MC ALGER 1", "MC ALGER 2") that share one placeholder
                # swimmer — dedupe by time so each squad keeps its row,
                # while re-imports of the same squad stay idempotent.
                existing = Result.objects.filter(
                    swimmer=swimmer,
                    championship=championship,
                    event=db_event,
                    round_type=round_type,
                    category=category,
                    time_centiseconds=time_cs,
                ).first()
                if not existing:
                    # TC and per-category files publish the same relay swim
                    # (identical club/round/time) with and without an age
                    # category — blank matches any category, like the
                    # individual dedupe below.
                    twin_qs = Result.objects.filter(
                        swimmer=swimmer,
                        championship=championship,
                        event=db_event,
                        round_type=round_type,
                        time_centiseconds=time_cs,
                    )
                    existing = (twin_qs.filter(category='') if category
                                else twin_qs.exclude(category='')).first()
                    if existing and category and not existing.category:
                        # Adopt the richer per-category label
                        existing.category = category
                        existing.save(update_fields=['category'])
                    if not existing and category:
                        existing = _same_group_twin(twin_qs, category)
                if existing:
                    claimed_results.add(existing.id)
                    # Refresh leg swimmers on re-import: earlier parser
                    # versions stored corrupted legs (merged names, stray
                    # "M13"/"W14" tokens from mixed relays) — a re-upload
                    # of the source file repairs them in place.
                    new_legs = _structured_relay_legs(
                        result_data, is_excel=is_excel_format,
                        leg_ids=special_leg_ids)
                    if new_legs and existing.relay_swimmers != new_legs:
                        existing.relay_swimmers = new_legs
                        existing.save(update_fields=['relay_swimmers'])
                    # Legacy rows stored the stripped club name; adopt the
                    # squad-numbered name so squads stay distinguishable.
                    if team and existing.team != team and not Result.objects.filter(
                            swimmer=swimmer, championship=championship,
                            event=db_event, round_type=round_type,
                            category=category, team__iexact=team,
                            time_centiseconds=time_cs).exists():
                        existing.team = team
                        existing.save(update_fields=['team'])
                    from .parsers.base import format_centiseconds
                    skipped_results += 1
                    skipped_details.append({
                        'swimmer': squad_name,
                        'event': event_data.get('event_name', ''),
                        'round': round_type,
                        'reason': f'Duplicate — same time {format_centiseconds(time_cs)} already exists',
                    })
                    continue
                # No same-time row. An unclaimed row with this exact team
                # name is a legacy merged row (old imports kept one "better
                # time" per club) — update it in place. Rows claimed by
                # other squads this run are never touched.
                same_team = Result.objects.filter(
                    swimmer=swimmer,
                    championship=championship,
                    event=db_event,
                    round_type=round_type,
                    category=category,
                    team__iexact=team,
                ).exclude(id__in=claimed_results).first()
                if same_team and same_team.manually_edited:
                    # Hand-edited relay row wins — leave it untouched.
                    claimed_results.add(same_team.id)
                    skipped_results += 1
                    skipped_details.append({
                        'swimmer': squad_name,
                        'event': event_data.get('event_name', ''),
                        'round': round_type,
                        'reason': 'Preserved manual edit — re-import did not overwrite',
                    })
                    continue
                if same_team and time_cs > 0:
                    from .points import calculate_points
                    gender_code = result_data.get('gender', 'M') or 'M'
                    same_team.time_centiseconds = time_cs
                    same_team.original_rank = source_rank(result_data.get('rank'))
                    same_team.team = team  # normalize team name
                    same_team.relay_swimmers = _structured_relay_legs(
                        result_data, is_excel=is_excel_format,
                        leg_ids=special_leg_ids) or same_team.relay_swimmers
                    same_team.fina_points = calculate_points(
                        time_cs, event_data.get('event_name', db_event.name),
                        gender_code, championship.pool) or None
                    same_team.save()
                    claimed_results.add(same_team.id)
                    created_results += 1
                    continue
                existing = None
            else:
                existing = Result.objects.filter(
                    swimmer=swimmer,
                    championship=championship,
                    event=db_event,
                    round_type=round_type,
                    category=category,
                ).first()
                if not existing:
                    # Federations release the same meet both as a TC
                    # ("toutes catégories") file with blank categories and a
                    # per-category file. Both describe the same physical
                    # swims, so a blank category matches any category —
                    # otherwise importing both files duplicates every result.
                    twin_qs = Result.objects.filter(
                        swimmer=swimmer,
                        championship=championship,
                        event=db_event,
                        round_type=round_type,
                    )
                    existing = (twin_qs.filter(category='') if category
                                else twin_qs.exclude(category='')).first()
                    if existing and category and not existing.category:
                        # Adopt the richer per-category label
                        existing.category = category
                        existing.save(update_fields=['category'])
                    if not existing and category:
                        existing = _same_group_twin(twin_qs, category)

            if existing:
                # A hand-edited result is the source of truth — never let a
                # re-import overwrite it, even with a faster time.
                if existing.manually_edited:
                    skipped_results += 1
                    skipped_details.append({
                        'swimmer': parsed_name,
                        'event': event_data.get('event_name', ''),
                        'round': round_type,
                        'reason': 'Preserved manual edit — re-import did not overwrite',
                    })
                # Keep the better time. A status row (DQ/DNS/DNF, time 0)
                # never overwrites a real time; a real time always replaces
                # a zero-time status row.
                elif time_cs > 0 and (existing.time_centiseconds <= 0
                                      or time_cs < existing.time_centiseconds):
                    existing.time_centiseconds = time_cs
                    existing.original_rank = source_rank(result_data.get('rank'))
                    existing.fina_points = result_data.get('fina_points', 0) or existing.fina_points
                    existing.is_hc = (status != 'OK')
                    existing.hc_type = status if status != 'OK' else ''
                    if result_data.get('reaction_time'):
                        existing.reaction_time = result_data['reaction_time']
                    if team:
                        existing.team = team
                    existing.save()
                    # Re-check records for this improved swim. Without this the
                    # end-of-import pass (filter id__in=claimed_results) skips it,
                    # so a corrected faster time never creates its Arab record.
                    claimed_results.add(existing.id)
                    created_results += 1
                else:
                    from .parsers.base import format_centiseconds
                    skipped_results += 1
                    existing_time = format_centiseconds(existing.time_centiseconds)
                    new_time = format_centiseconds(time_cs)
                    if existing.time_centiseconds == time_cs:
                        reason = f'Duplicate — same time {existing_time} already exists'
                    else:
                        reason = f'Duplicate — existing time {existing_time} is better than {new_time}'
                    skipped_details.append({
                        'swimmer': parsed_name,
                        'event': event_data.get('event_name', ''),
                        'round': round_type,
                        'reason': reason,
                    })
            else:
                # Parse relay swimmer splits into structured data
                relay_swimmers = None
                splits = None
                if not (is_relay or result_data.get('is_relay', False)):
                    raw_splits = result_data.get('split_times', [])
                    if raw_splits:
                        import re as _re
                        splits = []
                        for split_str in raw_splits:
                            s = str(split_str).strip()
                            # "50m: 00:25.77" / "50m : 25.77" → labeled split
                            m = _re.match(r'^(\d{2,4})m\s*:?\s*(\d{1,2}:\d{2}\.\d{2}|\d{1,2}\.\d{2})$', s)
                            # "25.77 (50m)" / "1:06.56 (100m)" → time-first labeled split
                            m2 = _re.match(r'^(\d{1,2}:\d{2}\.\d{2}|\d{1,2}\.\d{2})\s*\((\d{2,4})\s*m\)$', s)
                            if m:
                                dist, t = int(m.group(1)), m.group(2)
                            elif m2:
                                dist, t = int(m2.group(2)), m2.group(1)
                            elif _re.match(r'^(\d{1,2}:\d{2}\.\d{2}|\d{1,2}\.\d{2})$', s):
                                dist, t = None, s
                            else:
                                continue
                            # Strip leading zero-minutes: "00:25.77" → "25.77"
                            t = _re.sub(r'^0?0:', '', t)
                            splits.append({'distance': dist, 'time': t})
                        # Infer distances when the source gave bare times
                        if splits and any(sp['distance'] is None for sp in splits):
                            ev_dist = event_data.get('event_distance') or getattr(db_event, 'distance', 0) or 0
                            if ev_dist and ev_dist % len(splits) == 0:
                                seg = ev_dist // len(splits)
                                for i, sp in enumerate(splits):
                                    if sp['distance'] is None:
                                        sp['distance'] = seg * (i + 1)
                        splits = splits or None
                    # A 50m (or shorter) individual event is a single length —
                    # any "split" is just the finish duplicated or a lone 25m
                    # mark, which is noise. Never store splits for these.
                    ev_dist = (event_data.get('event_distance')
                               or getattr(db_event, 'distance', 0) or 0)
                    if ev_dist and ev_dist <= 50:
                        splits = None
                if is_relay or result_data.get('is_relay', False):
                    relay_swimmers = _structured_relay_legs(
                        result_data, is_excel=is_excel_format,
                        leg_ids=special_leg_ids) or None

                # Always calculate FINA points from World Aquatics base times
                from .points import calculate_points
                gender_code = result_data.get('gender', 'M') or 'M'
                fina_pts = calculate_points(
                    time_cs,
                    event_data.get('event_name', db_event.name),
                    gender_code,
                    championship.pool,
                ) if time_cs > 0 else 0
                if time_cs > 0 and not fina_pts:
                    # the file's wording for the event ("50 Fly") is not in the
                    # points table: use the site's own name for the same event
                    fina_pts = calculate_points(
                        time_cs, db_event.name,
                        gender_code if gender_code in ('M', 'F', 'X') else (swimmer.sex or 'M'),
                        championship.pool)

                new_result = Result.objects.create(
                    swimmer=swimmer,
                    championship=championship,
                    event=db_event,
                    round_type=round_type,
                    category=category,
                    team=team,
                    time_centiseconds=time_cs,
                    original_rank=source_rank(result_data.get('rank')),
                    fina_points=fina_pts or None,
                    age_at_competition=age_at_comp or None,
                    relay_swimmers=relay_swimmers,
                    splits=splits,
                    reaction_time=result_data.get('reaction_time') or None,
                    is_hc=(status != 'OK'),
                    hc_type=status if status != 'OK' else '',
                )
                claimed_results.add(new_result.id)
                created_results += 1

    # Auto-create teams from club names found in this import
    _progress('Creating teams…')
    from teams.utils import (auto_create_teams, apply_subclassification_country,
                             apply_national_meet_club_country)
    teams_created = auto_create_teams()

    # STRICT: every club at a National meet belongs to the host country
    # (manually-set club countries and genuine foreign guests exempt).
    apply_national_meet_club_country(championship)
    # National/Other meets: sub-classification names the meet's country,
    # so every club in this meet belongs to that country.
    apply_subclassification_country(championship)

    # Create Swimmer profiles for relay-only athletes. These appear as names
    # inside relay_swimmers JSON but have no individual results → no Swimmer
    # record. Without one they can't be clicked, have no profile page, and
    # relay medals aren't linked to them.
    # Upload Special meets never create relay-only profiles: the legs of an
    # imported relay may include foreign teammates who must not get accounts.
    relay_profiles_created = 0
    if not unpublished:
        _progress('Creating relay-only swimmer profiles…')
        relay_profiles_created = _create_relay_only_swimmers(championship)

    # TC source files publish some events without age categories: infer them
    # from the meet's own categorized results before awarding medals, so
    # every category keeps its own podium.
    from championships.categories import infer_blank_categories
    categories_inferred = infer_blank_categories(championship)

    # Re-award medals with Olympic tie rules. Upload Special meets are
    # profile-only data — they stay unpublished and must never mint medals
    # (or anything else that surfaces outside the swimmer profile).
    if not unpublished:
        _progress('Awarding medals…')
        from medals.utils import recompute_medals
        recompute_medals(championship)

    # Rebuild the day-by-day program from the source (accurate multi-day when
    # the file carries session dates, Day-1 fallback otherwise).
    program_items_created = rebuild_program(championship, preview_data)

    # Restamp per-result nationality for swimmers with nationality changes —
    # results just imported get the swimmer's current nationality, but swims
    # at meets before a nationality change should carry the old country.
    from swimmers.models import restamp_result_nationalities
    changed_swimmers = set()
    for r in championship.results.select_related('swimmer'):
        if r.swimmer_id not in changed_swimmers and r.swimmer.nationality_changes.exists():
            restamp_result_nationalities(r.swimmer)
            changed_swimmers.add(r.swimmer_id)

    # Safety net: a result's nationality is stamped from the swimmer at
    # creation (Result.save), but only if the swimmer already had one. When a
    # file supplies an athlete's country on some rows but not others — common
    # at international meets where home athletes carry no explicit code — the
    # earliest rows can be written before the nationality lands on the swimmer
    # and stay blank. Backfill them so the flag column is never empty when the
    # country is known. Manual edits are left untouched.
    blanks = list(championship.results.filter(
        nationality__isnull=True, swimmer__nationality__isnull=False,
        manually_edited=False).values('id', 'swimmer__nationality_id'))
    if blanks:
        Result.objects.bulk_update(
            [Result(id=b['id'], nationality_id=b['swimmer__nationality_id'])
             for b in blanks],
            ['nationality'], batch_size=500)

    # Auto-detect records from newly created results — but never from
    # Upload Special (unpublished) meets: their swims live on swimmer
    # profiles only and must not claim national/arab records.
    if not unpublished:
        _progress('Checking records…')
        from records.auto import check_and_update_records
        for r in championship.results.filter(id__in=claimed_results).select_related(
                'swimmer', 'swimmer__nationality', 'nationality', 'event', 'championship'):
            check_and_update_records(r)

    # Don't leave an empty meet behind: if we created the championship this
    # run but nothing landed on it (every row skipped, or a placeholder meet
    # group in a multi-meet Excel with no importable results), delete it so it
    # never shows up as an empty meet on the site.
    if championship_created_now and not championship.results.exists():
        deleted_id = championship.id
        championship.delete()
        return {
            'championship_id': None,
            'championship_name': championship.name,
            'created_swimmers': created_swimmers,
            'matched_swimmers': matched_swimmers,
            'nationality_changes': nationality_changes,
            'skipped_swimmers': skipped_swimmers,
            'created_results': created_results,
            'skipped_results': skipped_results,
            'skipped_details': skipped_details,
            'teams_created': teams_created,
            'categories_inferred': categories_inferred,
            'program_items_created': program_items_created,
            'empty_meet_discarded': deleted_id,
        }

    return {
        'championship_id': championship.id,
        'championship_name': championship.name,
        'created_swimmers': created_swimmers,
        'matched_swimmers': matched_swimmers,
        'nationality_changes': nationality_changes,
        'skipped_swimmers': skipped_swimmers,
        'created_results': created_results,
        'skipped_results': skipped_results,
        'skipped_details': skipped_details,
        'teams_created': teams_created,
        'categories_inferred': categories_inferred,
        'program_items_created': program_items_created,
    }


def _maybe_record_nationality_change(swimmer, result_data, championship,
                                     fallback_country=None):
    """When a matched swimmer shows up under a new country, keep the same
    profile but switch their current nationality and record the transfer.

    Only fires when the result carries an explicit nationality code (never
    the meet-country fallback), and only when this meet is at least as
    recent as everything already known about the swimmer — importing an
    old historical meet must not revert a nationality.

    When the file has NO explicit nationality, a national meet whose
    classification scheme names a country (``fallback_country``) is
    authoritative for everyone in it — so fill a *blank* profile with that
    fallback. This mirrors the create path, which already stamps new
    swimmers with the fallback, so existing code-less swimmers aren't left
    nationality-less. Manual edits still win, and a known nationality is
    never overwritten by a guess.
    """
    if swimmer is None or swimmer.is_relay_team or not championship.date:
        return False

    nat_code = (result_data.get('nationality_code') or '').strip()
    has_explicit = bool(nat_code) and not result_data.get('nationality_inferred')
    if not has_explicit:
        if (fallback_country is not None and swimmer.nationality_id is None
                and not swimmer.manually_edited):
            swimmer.nationality = fallback_country
            swimmer.save(update_fields=['nationality'])
            return True
        return False
    new_country = resolve_or_stub_country(nat_code)
    if not new_country or new_country.id == swimmer.nationality_id:
        return False

    # Filling a blank is not a transfer: if the profile has no nationality yet
    # and the file states one, always adopt it. This honours the rule "if the
    # file has a nationality, show it for everyone in the meet". Manual edits
    # still win.
    if swimmer.nationality_id is None:
        if swimmer.manually_edited:
            return False
        swimmer.nationality = new_country
        swimmer.save(update_fields=['nationality'])
        return True

    # A *different* known nationality never switches this profile. Under the
    # identity rule, a swim under another country belongs to a separate account
    # (the matcher creates/keeps one profile per nationality), so we never
    # rewrite an existing known nationality here.
    return False


def _is_open_category(label):
    """An open event has no category line of its own in the program."""
    from core.age_categories import is_open
    return is_open(label)


def _same_group_twin(twin_qs, category):
    """The already-imported result of the same swim whose age category is
    the same group under another spelling ("19+" stored, "19 and above" in
    the file being imported now). Without this, importing a meet again from
    a file that words its categories differently would duplicate every
    result. The file's wording is adopted, since the category is always
    shown as the file names it — unless the result was edited by hand."""
    from core.age_categories import category_key
    key = category_key(category)
    for row in twin_qs.exclude(category='').exclude(category=category)[:20]:
        if category_key(row.category) == key:
            if not row.manually_edited:
                row.category = category
                row.save(update_fields=['category'])
            return row
    return None


def _create_relay_only_swimmers(championship):
    """Create Swimmer profiles for athletes who only appear in relay legs.

    Relay leg names are stored in Result.relay_swimmers JSON. If a leg
    swimmer has no individual results (and therefore no Swimmer row), this
    creates one so they get a clickable profile page and relay medals.
    """
    from swimmers.models import Swimmer

    created = 0
    relay_results = championship.results.filter(
        relay_swimmers__isnull=False,
        event__is_relay=True,
    ).select_related('swimmer')

    for r in relay_results:
        if not r.relay_swimmers:
            continue
        # The relay team's nationality applies to its leg swimmers
        team_nat_id = r.nationality_id or (r.swimmer.nationality_id if r.swimmer else None)
        team_sex = r.swimmer.sex if r.swimmer else 'M'

        for leg in r.relay_swimmers:
            name = leg.get('name', '') if isinstance(leg, dict) else (leg if isinstance(leg, str) else '')
            if not name or len(name) < 2:
                continue
            # Garbage guard: cumulative-split lines ("1:17.54 (25.1") and
            # rank-glued strings ("15hamza ASIF") are not athlete names.
            # Real names never contain digits.
            if re.search(r'\d', name):
                continue
            # Check if a Swimmer profile already exists (case-insensitive)
            if Swimmer.objects.filter(name__iexact=name, is_relay_team=False).exists():
                continue
            # Also check with token-set match (different word order)
            name_tokens = set(name.upper().split())
            if len(name_tokens) < 2:
                continue
            # Quick check: any swimmer whose name contains all the same tokens?
            qs = Swimmer.objects.filter(is_relay_team=False)
            for tok in list(name_tokens)[:4]:
                qs = qs.filter(name__icontains=tok)
            if qs.exists():
                continue
            # Create the profile
            from core.models import Country
            nat = None
            if team_nat_id:
                nat = Country.objects.filter(id=team_nat_id).first()
            Swimmer.objects.create(
                name=name,
                nationality=nat,
                sex=team_sex,
                is_relay_team=False,
            )
            created += 1
    return created


def _structured_relay_legs(result_data, is_excel=False, leg_ids=None):
    """Structured relay legs for Result.relay_swimmers, honouring the true
    leg numbers when the parser kept them (relay_leg_orders parallel to
    split_times). A file that tracks only some athletes stores partial legs:
    when the first stored leg is not leg 1 of the relay, it is flagged
    first_leg=False so its flying-start split never counts as an individual
    time (relay_first_leg_split_cs checks this flag).

    Each leg carries its true 'order' (leg number) when known, and
    'swimmer_id' when the leg's file name was hand-matched to an existing
    profile (leg_ids: NAME_UPPER -> swimmer id) — the profile looks relays
    up by id first, so matched athletes see their relays even when their
    profile name is spelled differently from the file.
    """
    legs = _parse_relay_legs(
        result_data.get('split_times', []) or [], is_excel=is_excel)
    orders = result_data.get('relay_leg_orders') or []
    for i, leg in enumerate(legs):
        if i < len(orders):
            leg['order'] = orders[i]
        sid = (leg_ids or {}).get((leg.get('name') or '').strip().upper())
        if sid:
            leg['swimmer_id'] = sid
    if legs and orders and orders[0] != 1:
        legs[0]['first_leg'] = False
    return legs


def _parse_relay_legs(raw_splits, is_excel=False):
    """Turn parsed relay leg strings ("Ali TAMER SAYED 0:50.38" or just a
    name) into structured {name, split_time} dicts.

    Applies the same UPPERCASE surname-order fix as individual swimmers
    (unless source is Excel, where names are kept verbatim).
    """
    legs = []
    for split_str in raw_splits:
        m = re.search(r'(\d{1,2}:\d{2}\.\d{2}|\d{1,2}\.\d{2})$', split_str.strip())
        if m:
            raw_name = split_str[:m.start()].strip()
            name = raw_name if is_excel else normalize_swimmer_name(raw_name)
            legs.append({'name': name, 'split_time': m.group(1)})
        else:
            raw_name = split_str.strip()
            name = raw_name if is_excel else normalize_swimmer_name(raw_name)
            legs.append({'name': name, 'split_time': ''})
    return legs


def _fill_classification_from_file(championship, meet_info):
    """Give an existing meet the file's classification / sub-classification
    where it has none of its own."""
    from championships.models import Classification, SubClassification
    fields = []
    cls_name = (meet_info.get('classification') or '').strip()
    if not championship.classification_id and cls_name:
        championship.classification = (
            Classification.objects.filter(name__iexact=cls_name).first()
            or Classification.objects.create(name=cls_name))
        fields.append('classification')
    sub_name = (meet_info.get('sub_classification') or '').strip()
    if (not championship.sub_classification_id and sub_name
            and championship.classification_id):
        championship.sub_classification = (
            SubClassification.objects.filter(
                classification_id=championship.classification_id,
                name__iexact=sub_name).first()
            or SubClassification.objects.create(
                classification_id=championship.classification_id, name=sub_name))
        fields.append('sub_classification')
    if fields:
        championship.save(update_fields=fields)


def _create_swimmer(result_data, fallback_country=None, is_excel_format=False, egypt_format=False,
                    overrides=None):
    """Create a new swimmer from parsed result data.

    overrides: admin-edited details from the import review UI
    ({name, nationality_code, birth_year, gender, club}) — they replace the
    parsed values and, being manual edits, mark the profile manually_edited.
    """
    if overrides:
        result_data = dict(result_data)
        if (overrides.get('name') or '').strip():
            result_data['swimmer_name'] = overrides['name'].strip()
        if (overrides.get('nationality_code') or '').strip():
            result_data['nationality_code'] = overrides['nationality_code'].strip().upper()
        if overrides.get('birth_year'):
            try:
                result_data['birth_year'] = int(overrides['birth_year'])
                result_data['date_of_birth'] = ''
            except (TypeError, ValueError):
                pass
        if overrides.get('gender') in ('M', 'F'):
            result_data['gender'] = overrides['gender']
        if (overrides.get('club') or '').strip():
            result_data['club'] = overrides['club'].strip()
            result_data['team_override'] = ''
    birth_year = result_data.get('birth_year', 0) or None

    gender = result_data.get('gender', 'M')
    if gender not in ('M', 'F'):
        gender = 'M'

    # Resolve nationality: explicit code > club-as-country > fallback.
    # An explicit code we don't recognise is kept verbatim (flag-less stub)
    # rather than silently reassigned to the host country.
    nationality = None
    nat_code = result_data.get('nationality_code', '')
    if nat_code:
        nationality = resolve_or_stub_country(nat_code)
    # National meet foreigner detection: if the club name resolves as a
    # country DIFFERENT from the host, the swimmer is a foreigner.
    if not nationality and fallback_country:
        club_name = result_data.get('club', '').strip()
        team_override = result_data.get('team_override', '').strip()
        foreign_name = team_override or club_name
        if foreign_name and len(foreign_name) > 3:
            from importer.matcher import resolve_country
            club_country = resolve_country(foreign_name)
            if club_country and club_country.id != fallback_country.id:
                nationality = club_country
    if not nationality:
        nationality = fallback_country

    from teams.utils import is_valid_team_name
    club = result_data.get('club', '').strip()
    if club and (club.upper() == 'LP' or not is_valid_team_name(club)):
        club = ''

    # STRICT RULE: Excel imports have exact names — never normalize them.
    if is_excel_format:
        name = result_data['swimmer_name'].strip()
    else:
        name = normalize_swimmer_name(result_data['swimmer_name'])
    # Egyptian convention: first name as-is, all subsequent words UPPERCASE.
    # Applied to every name in an Egyptian meet (egypt_format) — including
    # Excel exact names, because Egyptian federation files are Excel exports —
    # and also whenever the swimmer's own nationality is Egyptian.
    if egypt_format or (nationality and getattr(nationality, 'code', '') == 'EGY'):
        name = egyptian_name_format(name)

    # Parse full date of birth if available
    dob = None
    dob_str = result_data.get('date_of_birth', '')
    if dob_str:
        try:
            from datetime import date as _date
            parts = dob_str.split('-')
            dob = _date(int(parts[0]), int(parts[1]), int(parts[2]))
        except (ValueError, IndexError):
            pass

    swimmer = Swimmer.objects.create(
        name=name,
        date_of_birth=dob,
        birth_year=birth_year or (dob.year if dob else None),
        nationality=nationality,
        sex=gender,
        club=normalize_club_name(club),
        # Admin-edited details are manual edits — they always win over
        # future recomputes/re-imports.
        manually_edited=bool(overrides),
    )

    return swimmer


def _most_common_country(preview_data):
    """Find the most common nationality code in the parsed data."""
    from collections import Counter
    codes = Counter()
    for s in preview_data.get('swimmers', []):
        code = s.get('nationality_code', '')
        if code:
            codes[code] += 1
    if codes:
        most_common_code = codes.most_common(1)[0][0]
        return resolve_country(most_common_code)
    return None


_RELAY_GENDER_RE = re.compile(
    r'\b(men|women|boys|girls|messieurs|dames|garcons|garçons|filles|hommes|femmes)\b',
    re.IGNORECASE)
_RELAY_MIXED_RE = re.compile(r'\b(mixed|mixtes?)\b', re.IGNORECASE)


def canonical_relay_name(event_name, distance=0, stroke='', gender=''):
    """One canonical name per relay event, never gendered.

    The UI derives Men/Women from the team's sex, so relay Event names
    must not carry gender words — otherwise the same relay is stored as
    two events ('4x100 M Freestyle Relay' vs '... Relay Men'). 'Mixed'
    stays in the name because a team's sex field can't express it.
    """
    mixed = gender == 'X' or bool(_RELAY_MIXED_RE.search(event_name))
    if distance and stroke:
        from .parsers.base import normalize_event_name
        base = normalize_event_name(distance, stroke, is_relay=True)
    else:
        base = _RELAY_MIXED_RE.sub(' ', _RELAY_GENDER_RE.sub(' ', event_name))
        base = re.sub(r'\s+', ' ', base.replace('×', 'x')).strip()
    return f'{base} Mixed' if mixed else base


STROKE_ORDER = {
    'Freestyle': 10000,
    'Backstroke': 20000,
    'Breaststroke': 30000,
    'Butterfly': 40000,
    'Individual Medley': 50000,
    'Freestyle Relay': 60000,
    'Medley Relay': 70000,
}


def _compute_sort_order(stroke, distance, is_relay=False):
    """Compute a sort order that produces standard swimming program order."""
    base = STROKE_ORDER.get(stroke, 80000)
    if is_relay:
        base = max(base, 60000)
    # Within each stroke, sort by distance
    return base + distance


_VALID_STROKES = {
    'Freestyle', 'Backstroke', 'Butterfly', 'Breaststroke',
    'Individual Medley', 'Medley Relay', 'Freestyle Relay',
}
_VALID_INDIVIDUAL_DISTANCES = {25, 50, 100, 200, 400, 800, 1500}
_VALID_RELAY_DISTANCES = {50, 100, 200, 400, 800}


def repair_stroke(stroke, is_relay=False):
    """Repair corrupted stroke text from PDF extraction / French sources.

    Handles ligature artifacts ('Butter(cid:976)ly'), broken spacing
    ('Li bre') and French stroke names. Returns a valid stroke or ''.
    """
    s = re.sub(r'\(cid:\d+\)', '', stroke or '')
    s = re.sub(r'[^A-Za-z ]', ' ', s)
    s = re.sub(r'\s+', ' ', s).strip()
    if s in _VALID_STROKES:
        return s
    key = s.replace(' ', '').lower()
    if 'relay' in key or is_relay:
        if 'medley' in key or 'nage' in key:
            return 'Medley Relay' if 'relay' in key else 'Individual Medley'
        if 'free' in key or 'libre' in key or 'nl' == key:
            return 'Freestyle Relay' if 'relay' in key else 'Freestyle'
    if 'butter' in key or 'papillon' in key or key == 'fly':
        return 'Butterfly'
    if 'back' in key or 'dos' in key:
        return 'Backstroke'
    if 'breast' in key or 'brasse' in key:
        return 'Breaststroke'
    if 'medley' in key or 'nages' in key or key == 'im':
        return 'Individual Medley'
    if 'free' in key or 'libre' in key or key == 'nl':
        return 'Freestyle'
    return ''


def repair_distance(distance, is_relay=False):
    """Sanity-check a parsed event distance; repair known glitches.

    '4 x 100' sometimes gets read as the number 4100 (→ leg 100).
    Returns a valid distance or 0.
    """
    try:
        d = int(distance)
    except (TypeError, ValueError):
        return 0
    if not is_relay:
        return d if d in _VALID_INDIVIDUAL_DISTANCES else 0
    if d in _VALID_RELAY_DISTANCES:
        return d
    # "4100" / "450" / "4200" = '4' + leg distance glued together
    s = str(d)
    if s.startswith('4') and s[1:].isdigit() and int(s[1:]) in {50, 100, 200}:
        return 4 * int(s[1:])
    return 0


def rebuild_program(championship, preview_data):
    """(Re)build a meet's day-by-day program from a parsed source file.

    One program line per distinct (event, gender, session, age category) in the
    source. When the file carries a per-event session date the line lands on its
    real day (Day 1 = championship.date); events with no date fall back to Day 1
    in event order — files that only give a meet-level date range genuinely
    don't say which day an event was swum.

    Auto-generated lines from a previous import are wiped and regenerated, so a
    re-import stays accurate. Admin-entered lines (is_auto=False) are never
    touched. Returns the number of program lines created.
    """
    from championships.models import ProgramItem

    event_cache = {}
    for db_event in Event.objects.all():
        event_cache[db_event.name.upper()] = db_event

    entries = []      # [date_iso, db_event, gender, session, age_cat]
    seen = {}         # (event_id, gender, session, age_cat) -> entry list
    for event_data in preview_data.get('events', []):
        db_event = _find_event(event_data, event_cache)
        if not db_event:
            continue
        session_date = event_data.get('session_date') or ''
        session_day = event_data.get('session_day') or 0
        session = ROUND_TO_SESSION.get(event_data.get('round_type') or '', '')
        prog_ag = event_data.get('age_group') or ''
        if _is_open_category(prog_ag):
            prog_ag = ''
        prog_gender = event_data.get('gender') or 'X'
        # Key on the day-relevant fields (not the date) so an event that has a
        # date on one round and none on another is not duplicated; a real date
        # wins over a blank one for placement.
        key = (db_event.id, prog_gender, session, prog_ag)
        if key in seen:
            if session_date:
                seen[key][0] = session_date
            if session_day:
                seen[key][1] = session_day
        else:
            entry = [session_date, session_day, db_event, prog_gender,
                     session, prog_ag]
            seen[key] = entry
            entries.append(entry)

    ProgramItem.objects.filter(championship=championship, is_auto=True).delete()
    next_order = {}  # day -> next order value (after any admin lines)
    for pi in ProgramItem.objects.filter(championship=championship):
        next_order[pi.day] = max(next_order.get(pi.day, 0), pi.order + 1)

    created = 0
    for date_iso, day_num, db_event, prog_gender, session, prog_ag in entries:
        day = 1
        if day_num:
            # Source gave an explicit day number (no absolute dates).
            day = max(1, min(int(day_num), 30))
        d = _parse_date(date_iso) if date_iso else None
        if d and championship.date:
            day = (d - championship.date).days + 1
            # A date before the stored start means our start date is wrong —
            # only safe to shift it for a brand-new meet with no results yet.
            if day < 1 and not championship.results.exists():
                championship.date = d
                championship.save(update_fields=['date'])
                day = 1
            if day < 1 or day > 30:
                day = 1
        _, was_created = ProgramItem.objects.get_or_create(
            championship=championship, day=day, event=db_event,
            gender=prog_gender, session=session, age_category=prog_ag,
            defaults={'order': next_order.get(day, 0), 'is_auto': True},
        )
        if was_created:
            next_order[day] = next_order.get(day, 0) + 1
            created += 1
    return created


def _find_event(event_data, event_cache):
    """Find a matching Event in the database."""
    event_name = event_data.get('event_name', '')
    is_relay = event_data.get('is_relay', False) or 'relay' in event_name.lower() or '4x' in event_name.lower() or '4×' in event_name.lower()

    # Repair corrupted stroke/distance so we never create junk events
    # like '100 M Butter(cid:976)ly' or '4x1025 M Freestyle Relay'.
    distance = repair_distance(event_data.get('distance', 0), is_relay)
    stroke = repair_stroke(event_data.get('stroke', ''), is_relay)

    if is_relay:
        event_name = canonical_relay_name(
            event_name, distance, stroke, event_data.get('gender', ''))

    # For individual events, try canonical name first
    if distance and stroke and not is_relay:
        standard_name = f'{distance} M {stroke}'
        if standard_name.upper() in event_cache:
            return event_cache[standard_name.upper()]

    # Try exact match on parsed name
    if event_name.upper() in event_cache:
        return event_cache[event_name.upper()]

    # Try partial match (but don't match relay to individual or vice versa)
    # Skip partial matching for relay events — they need exact name match
    # because Mixed relays are a different event from single-sex ones
    if not is_relay and distance and stroke:
        for db_name, db_event in event_cache.items():
            if str(distance) in db_name and stroke.upper() in db_name:
                if not db_event.is_relay:
                    return db_event

    # Create new event if not found
    if distance and stroke:
        if is_relay:
            final_name = event_name  # canonical name built above
        else:
            # Always use canonical format for individual events
            final_name = f'{distance} M {stroke}'
        event = Event.objects.create(
            name=final_name,
            distance=distance,
            stroke=stroke,
            is_relay=is_relay,
            sort_order=_compute_sort_order(stroke, distance, is_relay),
        )
        event_cache[event.name.upper()] = event
        return event

    return None


def _parse_date(date_text):
    """Try to parse a date from various formats."""
    if not date_text:
        return date.today()

    # Skip non-date text
    if 'qualifying' in date_text.lower() or 'record' in date_text.lower():
        return date.today()

    # Try DD/MM/YYYY or D/M/YYYY
    m = re.search(r'(\d{1,2})/(\d{1,2})/(\d{4})', date_text)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass

    # Try DD-MM-YYYY
    m = re.search(r'(\d{1,2})-(\d{1,2})-(\d{4})', date_text)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass

    # Try YYYY-MM-DD
    m = re.search(r'(\d{4})-(\d{1,2})-(\d{1,2})', date_text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass

    # Try to extract just a year
    m = re.search(r'(\d{4})', date_text)
    if m:
        return date(int(m.group(1)), 1, 1)

    return date.today()
