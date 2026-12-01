"""
Auto-detect file format and route to the correct parser.
Supports: PDF, HTML, Excel files.
Passes filename to parsers for pool detection.
"""
import functools
import os
import re

import pdfplumber

from . import splash_parser, hytek_parser, frmn_parser, nat2i_parser, omega_parser, ffn_parser, msecm_parser, aprace_parser, musz_parser, microplus_parser, fina_parser
from .base import ParsedMeet, detect_pool


def _post_process_meet(meet):
    """Apply standard post-processing to a parsed meet."""
    from .base import (drop_general_duplicate_results, drop_open_classification_duplicates,
                       promote_lone_heats_to_finals, drop_heats_if_finals_exist)
    meet = drop_general_duplicate_results(meet)
    meet = drop_open_classification_duplicates(meet)
    meet = promote_lone_heats_to_finals(meet)
    return drop_heats_if_finals_exist(meet)


def detect_and_parse(file_path):
    """
    Auto-detect the format of a swimming results file and parse it.
    Returns a ParsedMeet object, or a list of ParsedMeet for multi-meet Excel files.
    """
    ext = os.path.splitext(file_path)[1].lower()
    filename = os.path.basename(file_path)

    if ext in ('.html', '.htm'):
        result = _parse_html(file_path, filename)
    elif ext in ('.pdf',):
        result = _parse_pdf(file_path, filename)
    elif ext in ('.xlsx', '.xls', '.csv'):
        result = _parse_excel(file_path, filename)
    else:
        raise ValueError(f'Unsupported file type: {ext}')

    if isinstance(result, list):
        return [_post_process_meet(m) for m in result]
    return _post_process_meet(result)


def detect_and_parse_upload(uploaded_file):
    """
    Parse a Django UploadedFile. Writes to a temp file first.
    Preserves original filename for pool detection.
    """
    import tempfile
    original_name = uploaded_file.name
    ext = os.path.splitext(original_name)[1].lower()

    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
        for chunk in uploaded_file.chunks():
            tmp.write(chunk)
        tmp_path = tmp.name

    try:
        # Parse with temp path but pass original filename
        ext_lower = ext
        if ext_lower in ('.html', '.htm'):
            result = _parse_html(tmp_path, original_name)
        elif ext_lower in ('.pdf',):
            result = _parse_pdf(tmp_path, original_name)
        elif ext_lower in ('.xlsx', '.xls', '.csv'):
            result = _parse_excel(tmp_path, original_name)
        else:
            raise ValueError(f'Unsupported file type: {ext}')

        if isinstance(result, list):
            return [_post_process_meet(m) for m in result]
        return _post_process_meet(result)
    finally:
        os.unlink(tmp_path)


def _parse_pdf(file_path, filename=''):
    """Extract text from PDF and route to correct parser."""
    import gc
    with pdfplumber.open(file_path) as pdf:
        num_pages = len(pdf.pages)
        # For format detection, only read the first few pages (saves time on large PDFs)
        detect_limit = min(num_pages, 5)
        detect_parts = []
        for page in pdf.pages[:detect_limit]:
            detect_parts.append(page.extract_text() or '')
            page.flush_cache()
        detect_text = '\n'.join(detect_parts)
        del detect_parts
        gc.collect()

    if not detect_text.strip():
        raise ValueError('Could not extract text from PDF. The file may be image-based.')

    # Large books (Olympics, World Champs) can have 20+ pages of preamble
    # (table of contents, medal standings) before the actual results.
    # If no parser matched the first 5 pages, sample deeper.
    def _detect_deeper():
        nonlocal detect_text
        with pdfplumber.open(file_path) as pdf2:
            extra = min(len(pdf2.pages), 40)
            parts = []
            for page in pdf2.pages[:extra]:
                parts.append(page.extract_text() or '')
                page.flush_cache()
            detect_text = '\n'.join(parts)
            del parts
            gc.collect()

    # Detect pool from text + filename
    pool = detect_pool(detect_text, filename)

    # FINA/World Aquatics World Championships "Results Summary" book: a very
    # specific OMEGA layout (per-round pages, DOB column, Swim-Off rounds).
    # Must be checked before omega_parser, which mishandles it (drops heats,
    # mis-classifies swim-offs).
    if fina_parser.detect_format(detect_text):
        full_text = _extract_simple(file_path)
        meet = fina_parser.parse(full_text)
    # Microplus (microplustiming.com) — per-page event+round format
    elif microplus_parser.detect_format(detect_text):
        full_text = _extract_simple(file_path)
        meet = microplus_parser.parse(full_text)
    # MÚSZ (LIVE.MUSZ.HU) has an unmistakable column header — check it first.
    elif musz_parser.detect_format(detect_text):
        full_text = _extract_simple(file_path)
        meet = musz_parser.parse(full_text)
    # Splash is more specific than HY-TEK — check Splash first
    # (some Splash PDFs also contain "meet manager" which triggers HY-TEK detection)
    elif splash_parser.detect_format(detect_text):
        # Splash PDFs often have overlapping club/time columns that garble
        # character order in default extraction ("D'Ora1n:00.89").
        # use_text_flow follows the PDF stream order and keeps them separate.
        full_text = _extract_text_flow(file_path)
        meet = splash_parser.parse(full_text)
    elif hytek_parser.detect_format(detect_text):
        full_text = _extract_columns(file_path)
        meet = hytek_parser.parse(full_text)
    elif omega_parser.detect_format(detect_text):
        full_text = _extract_simple(file_path)
        meet = omega_parser.parse(full_text)
    elif frmn_parser.detect_format(detect_text):
        # FRMN PDFs draw name/nationality/club as separate text objects that
        # physically overlap when a name is long: default extraction then
        # merges the surname into the NAT code ("EL MGHARI"+"MAR" ->
        # "EL MGHAMRIAR"), so the row fails the NAT anchor and the swimmer is
        # silently dropped — and it doubles the FINA-points digits. De-overlap
        # extraction (text-flow words re-sorted by x per line) keeps every
        # column intact; it is identical to default extraction on files with
        # no overlap, so it is safe to use unconditionally.
        full_text = _extract_deoverlap(file_path)
        meet = frmn_parser.parse(full_text)
    elif ffn_parser.detect_format(detect_text):
        # FFN PDFs have overlapping text layers that garble default
        # extraction (inserted stray letters, split times like "00:25 .44").
        # Stream order keeps each result line intact.
        full_text = _extract_text_flow(file_path)
        meet = ffn_parser.parse(full_text)
    elif aprace_parser.detect_format(detect_text):
        full_text = _extract_aprace(file_path)
        meet = aprace_parser.parse(full_text)
    elif msecm_parser.detect_format(detect_text):
        full_text = _fix_cid_ligatures(_extract_simple(file_path))
        meet = msecm_parser.parse(full_text)
    elif nat2i_parser.detect_format(detect_text):
        full_text = _extract_simple(file_path)
        meet = nat2i_parser.parse_text(full_text)
    elif num_pages > 10:
        # Large books with preamble: retry detection with more pages
        _detect_deeper()
        if fina_parser.detect_format(detect_text):
            full_text = _extract_simple(file_path)
            meet = fina_parser.parse(full_text)
        elif omega_parser.detect_format(detect_text):
            full_text = _extract_simple(file_path)
            meet = omega_parser.parse(full_text)
        else:
            meet = None
    else:
        meet = None

    if meet is None:
        simple_text = _extract_simple(file_path)
        # Try each parser and pick the one that extracts the most results
        results = []
        for parser in [splash_parser, hytek_parser, omega_parser, frmn_parser, ffn_parser, msecm_parser, aprace_parser]:
            try:
                if parser == hytek_parser:
                    text = _extract_columns(file_path)
                elif parser == frmn_parser:
                    text = simple_text
                else:
                    text = _extract_text_flow(file_path)
                m = parser.parse(text)
                results.append((m.total_results, m))
            except Exception:
                continue

        if results:
            results.sort(key=lambda x: x[0], reverse=True)
            meet = results[0][1]
            if meet.total_results > 0:
                meet.source_format += '_fallback'
            else:
                raise ValueError('Could not detect PDF format. No known parser matched.')
        else:
            raise ValueError('Could not detect PDF format. No known parser matched.')

    # Override pool with the smarter detection
    meet.pool = pool
    return meet


def _extract_simple(file_path):
    """Extract PDF text with default (position-sorted) extraction."""
    import gc
    parts = []
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            parts.append(page.extract_text() or '')
            page.flush_cache()
    text = '\n'.join(parts)
    del parts
    gc.collect()
    return text


def _extract_text_flow(file_path):
    """Extract PDF text following the content-stream order.

    Splash/FRMN PDFs draw the club name and the time as separate text objects
    that can physically overlap in x-position. Default (position-sorted)
    extraction interleaves their characters ("D'Ora1n:00.89"); stream-order
    extraction keeps each text object intact.
    """
    import gc
    parts = []
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            parts.append(page.extract_text(use_text_flow=True) or '')
            page.flush_cache()
    text = _fix_cid_ligatures('\n'.join(parts))
    del parts
    gc.collect()
    return text


def _extract_aprace(file_path):
    """Extract swimming.events (AP Race) 'grouped by day/stage' PDFs.

    These PDFs draw each glyph as a separate text object and omit the space
    character, so position-sorted extraction interleaves overlapping columns
    ("D'Ora1n:00.89") and text-flow glues adjacent words together
    ("IsabelGose", "GER-Germany"). Rebuilding rows from word boxes recovers
    clean lines: extract_words(x_tolerance) merges intra-word glyphs while the
    real blank gaps between name/age/club still separate words, then words are
    clustered into lines by their vertical position and read left-to-right.
    """
    import gc
    parts = []
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            words = page.extract_words(x_tolerance=1.5)
            if not words:
                page.flush_cache()
                continue
            words.sort(key=lambda w: w['top'])
            lines = []
            for w in words:
                if lines and abs(w['top'] - lines[-1][0]['top']) < 3:
                    lines[-1].append(w)
                else:
                    lines.append([w])
            for lw in lines:
                lw.sort(key=lambda w: w['x0'])
                parts.append(' '.join(w['text'] for w in lw))
            page.flush_cache()
    text = _fix_diaeresis('\n'.join(parts))
    del parts
    gc.collect()
    return text


import re as _re_module

# Spacing-diaeresis glyphs (U+00A8) that some swimming.events fonts emit
# after the base vowel instead of a precomposed umlaut ("Bu¨ssing" → "Büssing").
_DIAERESIS_MAP = {
    'a\u00a8': 'ä', 'o\u00a8': 'ö', 'u\u00a8': 'ü', 'e\u00a8': 'ë',
    'i\u00a8': 'ï', 'y\u00a8': 'ÿ',
    'A\u00a8': 'Ä', 'O\u00a8': 'Ö', 'U\u00a8': 'Ü',
}


def _fix_diaeresis(text):
    """Recompose 'vowel + U+00A8' spacing-diaeresis pairs into umlauts."""
    for k, v in _DIAERESIS_MAP.items():
        text = text.replace(k, v)
    return text


# CID codes for ligatures that pdfplumber can't decode from some fonts.
_CID_MAP = {
    '(cid:976)': 'f',    # f glyph (some HyTek fonts store it as CID)
    '(cid:975)': 'fi',   # ﬁ ligature
    '(cid:64257)': 'fi',
    '(cid:64258)': 'fl',
}
_CID_RE = _re_module.compile(r'\(cid:\d+\)')


def _fix_cid_ligatures(text):
    """Replace (cid:NNN) ligature placeholders with actual characters."""
    def _replace(m):
        return _CID_MAP.get(m.group(0), '')
    return _CID_RE.sub(_replace, text)


def _has_overlapping_text(words, tolerance=2):
    """Check if a page's words have overlapping x-positions on any line.

    Some HyTek PDFs render name/age/team as separate text objects whose
    characters physically overlap. Default extraction interleaves characters
    from different objects, garbling names ("Hassan A 1L4 NeJoarmdaanit").
    """
    lines = {}
    for w in words:
        ly = round(w['top'] / 5) * 5
        lines.setdefault(ly, []).append(w)
    overlap_count = 0
    for line_words in lines.values():
        sw = sorted(line_words, key=lambda w: w['x0'])
        for j in range(1, len(sw)):
            if sw[j]['x0'] < sw[j - 1]['x1'] - tolerance:
                overlap_count += 1
                if overlap_count >= 3:
                    return True
    return False


def _extract_page_deoverlap(page):
    """Extract text from a page with overlapping text objects.

    Uses text_flow to get intact words (no character interleaving), then
    sorts them by position. Words that belong to the same line (within 4pt
    y-tolerance) are joined with spaces.
    """
    flow_words = page.extract_words(use_text_flow=True, keep_blank_chars=True)
    if not flow_words:
        return ''
    # Cluster words into lines using a merge approach (avoids rounding
    # boundary issues where 0.12pt differences split a line in two).
    flow_words.sort(key=lambda w: w['top'])
    lines = []
    for w in flow_words:
        if lines and abs(w['top'] - lines[-1][0]['top']) < 4:
            lines[-1].append(w)
        else:
            lines.append([w])
    page_lines = []
    for line_words in lines:
        line_words.sort(key=lambda w: w['x0'])
        page_lines.append(' '.join(w['text'] for w in line_words))
    return '\n'.join(page_lines)


def _extract_deoverlap(file_path):
    """Whole-document de-overlap extraction (see _extract_page_deoverlap)."""
    import gc
    parts = []
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            parts.append(_extract_page_deoverlap(page))
            page.flush_cache()
    text = '\n'.join(parts)
    del parts
    gc.collect()
    return text


def _row_start_xs(words):
    """x0 of every rank/header word that begins a row (nothing to its left).

    In a HY-TEK grid, result ranks ("1", "2", ...) and event headers ("#7",
    "(#7") start at each column's left edge. A word is a row-start when no
    other word ends just to its left on the same text line — this rejects age
    tokens like the "17" in "Robertson, Hannah K 17 RSA", which also look
    like small integers but sit mid-row."""
    by_row = {}
    for w in words:
        by_row.setdefault(round(w['top'] / 3.0), []).append(w)
    xs = []
    for w in words:
        t = w['text']
        is_rank = bool(_re_module.match(r'^\*?\d{1,3}$', t)) and 1 <= int(t.lstrip('*')) <= 99
        is_hdr = t.startswith('#') or t.startswith('(#')
        if not (is_rank or is_hdr):
            continue
        row = by_row.get(round(w['top'] / 3.0), ())
        # Nearest word ending to the left, and nearest starting to the right.
        left_gap = None
        right = None
        for w2 in row:
            if w2 is w:
                continue
            if w2['x1'] <= w['x0']:
                g = w['x0'] - w2['x1']
                if left_gap is None or g < left_gap:
                    left_gap = g
            elif right is None or w2['x0'] < right['x0']:
                right = w2
        # A real column start is a rank/header with no word close to its left
        # (true row start) OR one immediately followed by a "Last," name — the
        # HY-TEK result signature. Age tokens ("... Shamaa 13 COL") fail both:
        # a name sits ~25-60pt to their left and a team code (no comma) follows.
        is_row_start = left_gap is None or left_gap >= 80
        name_follows = (
            right is not None
            and right['x0'] - w['x1'] < 30
            and right['text'].endswith(',')
        )
        if is_hdr or is_row_start or name_follows:
            xs.append(w['x0'])
    return xs


def _detect_grid(file_path):
    """Detect a document-wide regular column grid (3+ evenly spaced columns).

    HY-TEK lays events out on a fixed geometry that's identical on every page,
    so the grid is a document-level property. We gather the left-edge x of all
    rank/header row-starts across the whole file, cluster them, and keep the
    column-left positions that recur across pages. Returns the sorted list of
    column-left x when a regular 3+-column grid is found, else None (so 1- and
    2-column PDFs keep using the existing per-page heuristics untouched).
    """
    import pdfplumber
    starts = []
    npages = 0
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            npages += 1
            words = page.extract_words()
            if words:
                starts.extend(_row_start_xs(words))
            page.flush_cache()
    if len(starts) < 12:
        return None
    starts.sort()
    clusters = []
    for x in starts:
        if clusters and x - clusters[-1][-1] < 40:
            clusters[-1].append(x)
        else:
            clusters.append([x])
    # A real column holds a large, comparable share of all row-starts; require
    # support proportional to both the page count and the busiest cluster so
    # stray numbers (relay legs, ages) don't invent an extra column.
    max_count = max(len(c) for c in clusters)
    min_support = max(npages, 0.4 * max_count)
    centers = sorted(sum(c) / len(c) for c in clusters if len(c) >= min_support)
    if len(centers) < 3:
        return None
    gaps = [centers[i + 1] - centers[i] for i in range(len(centers) - 1)]
    avg = sum(gaps) / len(gaps)
    if any(abs(g - avg) > avg * 0.3 for g in gaps):
        return None
    return centers


def _extract_by_grid(page, grid, tol=15):
    """Extract a page by bucketing each word into a column of the fixed grid.

    Each word is assigned to the right-most column whose left edge is at or
    before the word's start (within a small tolerance), so a long event header
    that overruns the narrow result gutter stays whole in its own column, and
    a split time in one column never glues onto the next column's header. Each
    column is then clustered into lines and emitted left-to-right so events
    stay in reading order.
    """
    words = page.extract_words(use_text_flow=True, keep_blank_chars=True)
    if not words:
        return ''
    buckets = [[] for _ in grid]
    for w in words:
        col = 0
        for i, gl in enumerate(grid):
            if w['x0'] >= gl - tol:
                col = i
        buckets[col].append(w)
    parts = []
    for bucket in buckets:
        if not bucket:
            continue
        bucket.sort(key=lambda w: w['top'])
        lines = []
        for w in bucket:
            if lines and abs(w['top'] - lines[-1][0]['top']) < 4:
                lines[-1].append(w)
            else:
                lines.append([w])
        for lw in lines:
            lw.sort(key=lambda w: w['x0'])
            parts.append(' '.join(w['text'] for w in lw))
    return '\n'.join(parts)


def _hytek_header_lines(page):
    """Top-of-page meet header (title/date) lines, skipping interleaved
    result rows. Used once, for the first page of a multi-column layout."""
    full_page_text = page.extract_text() or ''
    result_like = _re_module.compile(r'^\*?\d{1,3}\s+\S.*\d{1,2}[:.]\d{2}')
    header_lines = []
    for ln in full_page_text.split('\n')[:8]:
        ln = ln.strip()
        if not ln:
            continue
        if ln.startswith('Event ') or _re_module.match(
                r'^#?\s*\d*\s*(Boys|Girls|Men|Women|Mixed)\b.*Met(er|re)', ln):
            break
        if result_like.match(ln):
            continue
        header_lines.append(ln)
    return header_lines


def _extract_columns(file_path):
    """
    Extract text from a HY-TEK PDF handling two-column layouts and
    overlapping text objects.

    HY-TEK Meet Manager often produces PDFs with two columns of results
    side by side. Standard text extraction interleaves the columns,
    mixing results from different events. This function:
    1. Detects if a page has two-column layout
    2. Splits each page at the midpoint
    3. Extracts left column first, then right column
    4. Concatenates them sequentially so events are properly separated

    Additionally, some HyTek PDFs (e.g. FRMN-produced Arab championships)
    render name, age, and team as separate text objects whose characters
    physically overlap. For those pages, extraction uses text_flow to keep
    each text run intact and then sorts runs by position.
    """
    import pdfplumber

    all_text_parts = []
    header_extracted = False

    grid = _detect_grid(file_path)

    with pdfplumber.open(file_path) as pdf:
        for page_idx, page in enumerate(pdf.pages):
            page_width = page.width
            page_height = page.height
            mid_x = page_width / 2

            # Check if this page has two-column layout by looking for
            # content on both sides of the midpoint
            words = page.extract_words()
            if not words:
                continue

            # Regular 3+-column grid: bucket words per column and read
            # left-to-right so events stay separated (two-column split
            # would merge them).
            if grid and len(grid) >= 3:
                if not header_extracted:
                    hl = _hytek_header_lines(page)
                    if hl:
                        all_text_parts.append('\n'.join(hl))
                    header_extracted = True
                all_text_parts.append(_extract_by_grid(page, grid))
                del words
                page.flush_cache()
                continue

            left_words = [w for w in words if w['x0'] < mid_x - 20]
            right_words = [w for w in words if w['x0'] > mid_x - 20]

            # Heuristic: true two-column layout has "Event" headers or rank+comma-name
            # patterns starting on the RIGHT side (not just numbers like FINA points).
            # Relay leg lines ("1) Name, First 14 2) Name2, Second 14") span the
            # full width and look like rank+comma-name on the right — exclude them
            # by checking that no ")" precedes the digit on the same line.
            import re as _re
            right_event_headers = 0
            right_ranked_names = 0
            for wi, w in enumerate(words):
                if w['x0'] > mid_x:
                    if w['text'] == 'Event':
                        right_event_headers += 1
                    if _re.match(r'^\d{1,3}$', w['text']) and int(w['text']) <= 20:
                        # Reject if a ")" word sits on the same line just before
                        # this digit — that's a relay leg age, not a rank.
                        is_relay_age = False
                        for wp in words[max(0, wi-4):wi]:
                            if abs(wp['top'] - w['top']) < 3 and wp['text'].endswith(')'):
                                is_relay_age = True
                                break
                        if is_relay_age:
                            continue
                        for w2 in words[wi+1:wi+4]:
                            if abs(w2['top'] - w['top']) < 3 and ',' in w2['text']:
                                right_ranked_names += 1
                                break
            has_two_columns = right_event_headers >= 2 or right_ranked_names >= 3

            if has_two_columns:
                if not header_extracted:
                    full_page_text = page.extract_text() or ''
                    header_lines = []
                    result_like = _re.compile(
                        r'^\*?\d{1,3}\s+\S.*\d{1,2}[:.]\d{2}')  # rank ... time
                    for ln in full_page_text.split('\n')[:8]:
                        ln = ln.strip()
                        if not ln:
                            continue
                        if ln.startswith('Event ') or _re.match(
                                r'^(Boys|Girls|Men|Women|Mixed)\b.*Met(er|re)', ln):
                            break
                        # Full-page extraction interleaves both columns, so
                        # result rows can appear here — never treat them as header
                        if result_like.match(ln):
                            continue
                        header_lines.append(ln)
                    if header_lines:
                        all_text_parts.append('\n'.join(header_lines))
                    header_extracted = True

                left_max_x = max(w['x1'] for w in left_words) if left_words else mid_x
                right_min_x = min(w['x0'] for w in right_words) if right_words else mid_x
                split_x = (left_max_x + right_min_x) / 2

                if split_x < page_width * 0.3 or split_x > page_width * 0.7:
                    split_x = mid_x

                bbox = page.bbox
                left_crop = page.crop((bbox[0], bbox[1], split_x, bbox[3]))
                right_crop = page.crop((split_x, bbox[1], bbox[2], bbox[3]))

                left_text = _extract_page_deoverlap(left_crop)
                right_text = _extract_page_deoverlap(right_crop)

                all_text_parts.append(left_text)
                all_text_parts.append(right_text)
            else:
                # Use text_flow extraction for all single-column pages:
                # keeps each text run intact even when objects overlap
                # in x-position (common in HyTek PDFs from FRMN).
                all_text_parts.append(_extract_page_deoverlap(page))

            # Free memory after each page
            del words, left_words, right_words
            page.flush_cache()

    return _fix_cid_ligatures('\n'.join(all_text_parts))


def _parse_html(file_path, filename=''):
    """Read HTML and parse with nat2i parser."""
    for encoding in ['utf-8', 'iso-8859-1', 'latin-1', 'cp1252']:
        try:
            with open(file_path, 'r', encoding=encoding) as f:
                content = f.read()
            break
        except (UnicodeDecodeError, UnicodeError):
            continue
    else:
        with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()

    if nat2i_parser.detect_format(content):
        meet = nat2i_parser.parse(content)
    else:
        meet = nat2i_parser.parse(content)

    # Override pool with smarter detection
    meet.pool = detect_pool(content, filename)
    return meet


NAME_CANDIDATES = ['swimmer name', 'name', 'nom', 'swimmer', 'nageur', 'athlete']
TIME_CANDIDATES = ['team time', 'time', 'temps', 'tps', 'finals time', 'result']

# Cells that mean "no time swum" rather than a time
STATUS_CELL = None  # compiled lazily below


def _is_status_cell(text):
    """True for DQ/DNS/NT/'-' style cells that carry no swim time."""
    import re
    global STATUS_CELL
    if STATUS_CELL is None:
        STATUS_CELL = re.compile(
            r'^(dq|dsq|disq\w*|dns|dnf|ns|nt|n\.?c\.?|h\.?c\.?|scr|wdr|abd|frf|'
            r'-+|—|–|/|x)$', re.IGNORECASE)
    return bool(STATUS_CELL.match(text.strip()))


def _cell_dob(val):
    """Read a date-of-birth cell in any common format → 'YYYY-MM-DD' or ''.

    Handles: datetime objects, 'DD/MM/YYYY', 'MM/DD/YYYY', 'YYYY-MM-DD',
    'DD-Mon-YYYY', 'DD Mon YYYY', Excel date numbers, etc.
    """
    import datetime
    import pandas as pd

    if val is None:
        return ''
    try:
        # pd.NaT subclasses datetime, so this must run BEFORE the datetime
        # branch or an empty DoB cell crashes strftime ("NaTType does not
        # support strftime"). Covers float NaN and NaT alike.
        if pd.isna(val):
            return ''
    except (TypeError, ValueError):
        pass  # list-like or odd cell value — fall through to string parsing
    if isinstance(val, (datetime.datetime, pd.Timestamp)):
        return val.strftime('%Y-%m-%d')
    if isinstance(val, datetime.date):
        return val.isoformat()

    s = _safe_str(val).strip()
    if not s or s.lower() == 'nan':
        return ''

    # ISO format: 2001-11-17
    m = re.match(r'^(\d{4})-(\d{1,2})-(\d{1,2})', s)
    if m:
        return f'{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}'

    # DD/MM/YYYY or MM/DD/YYYY — use _infer_dayfirst logic
    m = re.match(r'^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})$', s)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), m.group(3)
        # If first number > 12, it must be the day
        if a > 12 and b <= 12:
            return f'{y}-{b:02d}-{a:02d}'
        if b > 12 and a <= 12:
            return f'{y}-{a:02d}-{b:02d}'
        # Ambiguous — assume DD/MM (international standard)
        return f'{y}-{b:02d}-{a:02d}'

    # "17 NOV 2001", "17-Nov-2001", "16 January 2009"
    _MON3 = {'jan': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'may': 5, 'jun': 6,
             'jul': 7, 'aug': 8, 'sep': 9, 'oct': 10, 'nov': 11, 'dec': 12}
    m = re.match(r'^(\d{1,2})[\s\-./]+([A-Za-z]{3,9})[\s\-./]+(\d{4})$', s)
    if m:
        mon = _MON3.get(m.group(2).lower()[:3])
        if mon:
            return f'{m.group(3)}-{mon:02d}-{int(m.group(1)):02d}'

    # "Nov 17, 2001" or "November 17, 2001"
    m = re.match(r'^([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})$', s)
    if m:
        mon = _MON3.get(m.group(1).lower()[:3])
        if mon:
            return f'{m.group(3)}-{mon:02d}-{int(m.group(2)):02d}'

    # Just a year: "2001" — not a DOB
    if re.match(r'^\d{4}$', s):
        return ''

    return ''


_WEEKDAYS = {'monday': 0, 'tuesday': 1, 'wednesday': 2, 'thursday': 3,
             'friday': 4, 'saturday': 5, 'sunday': 6}


def _weekday_date(text):
    """ISO date from "Saturday 4/4/2026"-style cells (Hy-Tek exports).

    The weekday name settles the M/D vs D/M ambiguity: only the
    interpretation whose weekday matches is returned. '' when the text
    isn't in this shape or neither reading fits.
    """
    import re
    import datetime
    m = re.match(r'^\s*([A-Za-z]+)\s+(\d{1,2})/(\d{1,2})/(\d{4})\s*$',
                 str(text or ''))
    if not m or m.group(1).lower() not in _WEEKDAYS:
        return ''
    wd = _WEEKDAYS[m.group(1).lower()]
    a, b, y = int(m.group(2)), int(m.group(3)), int(m.group(4))
    for mo, dy in ((a, b), (b, a)):  # try M/D first (Hy-Tek default), then D/M
        try:
            d = datetime.date(y, mo, dy)
        except ValueError:
            continue
        if d.weekday() == wd:
            return d.isoformat()
    return ''


def _cell_time_str(val):
    """Read a time cell exactly as the user meant it.

    Excel stores swim times in many shapes: plain text ("7:57.54"),
    time-formatted cells (datetime.time(7, 57, 54) really means 7:57.54),
    datetimes, timedeltas, numeric seconds, or day fractions. Convert each
    to canonical "m:ss.xx" text; return '' for empty/status cells.
    """
    import datetime
    import pandas as pd

    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ''
    if isinstance(val, pd.Timedelta):
        val = val.to_pytimedelta()
    if isinstance(val, datetime.timedelta):
        return _fmt_seconds(val.total_seconds())
    if isinstance(val, (datetime.datetime, pd.Timestamp)):
        val = val.time()
    if isinstance(val, datetime.time):
        if val.microsecond:
            # true m:ss.cc time — hour/minute are minutes, micros are centis
            secs = (val.hour * 60 + val.minute) * 60 + val.second + val.microsecond / 1e6
            return _fmt_seconds(secs)
        if val.hour:
            # "7:57.54" typed into a time cell arrives as 07:57:54
            return f'{val.hour}:{val.minute:02d}.{val.second:02d}'
        # "25.43" in a time cell arrives as 00:25:43
        return f'{val.minute}.{val.second:02d}'
    if isinstance(val, (int, float)):
        if 0 < val < 1:  # Excel day fraction
            return _fmt_seconds(val * 86400)
        return _fmt_seconds(float(val))
    text = str(val).strip()
    if not text or text.lower() == 'nan' or _is_status_cell(text):
        return ''
    # Hy-Tek exhibition marker ("X1:05.83") — a real swim, just non-scoring
    if text[:1] in ('X', 'x') and text[1:2].isdigit():
        text = text[1:]
    # Time-formatted cells sometimes round-trip as "HH:MM:SS" strings —
    # reinterpret exactly like the datetime.time branch above.
    import re
    hms = re.match(r'^(\d{1,2}):(\d{2}):(\d{2})(?:\.(\d+))?$', text)
    if hms:
        h, mi, s, frac = (int(hms.group(1)), int(hms.group(2)),
                          int(hms.group(3)), hms.group(4))
        if frac:
            secs = (h * 60 + mi) * 60 + s + float(f'0.{frac}')
            return _fmt_seconds(secs)
        if h:
            return f'{h}:{mi:02d}.{s:02d}'
        return f'{mi}.{s:02d}'
    # French decimal comma: "1:02,45"
    return text.replace(',', '.')


def _fmt_seconds(seconds):
    """Format seconds as swim time text ("57.54" / "2:05.30")."""
    if seconds <= 0:
        return ''
    cs = round(seconds * 100)
    minutes, rem = divmod(cs, 6000)
    if minutes:
        return f'{minutes}:{rem // 100:02d}.{rem % 100:02d}'
    return f'{rem // 100}.{rem % 100:02d}'


def _cell_int(val, allow_float=True):
    """Read an integer cell tolerating '1er', '1st', '2.0', ' 3 '."""
    import re
    import pandas as pd
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    if isinstance(val, (int, float)):
        return int(val)
    m = re.match(r'\s*(\d+)', str(val))
    return int(m.group(1)) if m else None


def _cell_reaction_time(val):
    """Read a start reaction-time cell ("0.68", 0.68, "+0.71", "0,74").

    Returns a normalized "0.68"-style string, or '' when the cell is
    empty, non-numeric, or outside the plausible 0.30–1.99s window
    (false starts print negatives; blanks/dashes mean not measured).
    """
    import pandas as pd
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ''
    if isinstance(val, (int, float)):
        num = float(val)
    else:
        s = str(val).strip().lstrip('+').replace(',', '.')
        if not s or s.lower() in ('nan', '-', '–', '—'):
            return ''
        try:
            num = float(s)
        except ValueError:
            return ''
    if not (0.30 <= num < 2.0):
        return ''
    return f'{num:.2f}'


_MEDAL_WORDS = {'gold': 1, 'silver': 2, 'bronze': 3, 'or': 1, 'argent': 2}

_STATUS_ALIASES = {
    'DNS': 'DNS', 'DID NOT START': 'DNS', 'SCR': 'DNS', 'WDR': 'DNS',
    'WD': 'DNS', 'FORFAIT': 'DNS',
    'DQ': 'DQ', 'DSQ': 'DQ', 'DISQ': 'DQ', 'DISQUALIFIED': 'DQ',
    'DNF': 'DNF', 'DID NOT FINISH': 'DNF',
    'NS': 'NS',
}


def _cell_rank(val):
    """Read a rank cell: numeric ("3", "1er") or a medal word (Gold=1)."""
    rank = _cell_int(val)
    if rank:
        return rank
    return _MEDAL_WORDS.get(_safe_str(val).strip().lower())


def _cell_status(val):
    """Recognize DNS/DQ/DNF/NS status text in a time cell."""
    s = _safe_str(val).upper().replace('.', '').strip()
    return _STATUS_ALIASES.get(s, '')


# marks that leave the swim's time standing: it is shown, but never ranks,
# medals or sets a record
# "NC" (non classé) keeps its own label — a timed non-classé swim shows "NC",
# not "HC" — while still being unranked (is_hc) like hors-concours.
_TIMED_MARKS = {'HC': 'HC', 'EXH': 'HC', 'HORS CONCOURS': 'HC', 'NC': 'NC', 'TLD': 'TLD'}
_DQ_WITH_TIME = re.compile(r'^(DQ|DSQ|DISQ)')


def _mark_text(val):
    """The letters in a Ranking or Status cell ("H.C.", "Frf n.d."), or ''
    for an empty cell, a number or a medal word."""
    text = re.sub(r'\s+', ' ', _safe_str(val)).strip()
    if not text or text.lower() in ('nan', '-', '–', '—', 'ok'):
        return ''
    if _cell_rank(val) or not re.search(r'[A-Za-z]', text):
        return ''
    return text


def _row_status(has_time, time_cell, rank_cell, status_cell):
    """How a results row is marked, read from its Status and Ranking cells.

    Federation sheets (Tunisia, Morocco, Algeria) carry swims that are not
    ordinary ranked results: "H.C." (hors concours) swims with a time, and
    rows with no time whose Status says why ("Frf n.d.", "Disqual.",
    "Abandon"). Every one of them is imported — a row is only skipped when
    it has neither a time nor any mark.

    Returns 'OK', 'HC'/'TLD' (time kept), the status as the file words it
    (at most 8 characters, the size of the field), or '' to skip the row.
    """
    status_txt = _mark_text(status_cell)
    rank_txt = _mark_text(rank_cell)
    norm = lambda t: t.upper().replace('.', '').strip()
    if has_time:
        for t in (status_txt, rank_txt):
            if norm(t) in _TIMED_MARKS:
                return _TIMED_MARKS[norm(t)]
        if status_txt and _DQ_WITH_TIME.match(norm(status_txt)):
            return _status_label(status_txt)
        return 'OK'
    label = status_txt or rank_txt
    if label and norm(label) in ('NC', 'HC', 'EXH'):
        # "not classified" with no time and no reason given
        return 'NC' if norm(label) == 'NC' else 'DNS'
    if label:
        return _status_label(label)
    return _cell_status(time_cell)


def _status_label(text):
    """A status as the file words it. Standard codes keep their standard
    form ("dsq" → DQ); anything longer than the field is shortened to the
    standard code it means."""
    key = text.upper().replace('.', '').strip()
    if key in _STATUS_ALIASES:
        return _STATUS_ALIASES[key]
    if len(text) <= 8:
        return text
    if key.startswith(('DISQ', 'DSQ')):
        return 'DQ'
    if key.startswith(('FORF', 'FRF', 'ABS', 'WITHD', 'SCRATCH', 'DID NOT START', 'NON PART')):
        return 'DNS'
    if key.startswith(('ABAND', 'DID NOT FINISH')):
        return 'DNF'
    return text[:8].strip()


def _excel_round(raw):
    """Map a Round cell to the site's round types, preserving specific
    round names from the source: Final A → Finals, Final B → Consolation,
    Final C/D → Final C/D, Junior Final → Junior Final, Swim-Off → Swim-off,
    Super Final → Finals, Preliminary/Heats → Prelims."""
    rl = _safe_str(raw).lower().strip()
    if not rl or rl == 'nan':
        return ''
    # Specific named rounds first (before generic 'final' match)
    if 'swim' in rl and 'off' in rl:
        return 'Swim-off'
    # French "Barrage (Finales)" IS a swim-off — must map before 'final'
    if 'barrage' in rl:
        return 'Swim-off'
    if 'junior' in rl and 'final' in rl:
        return 'Junior Final'
    if re.search(r'\bfinal\s*d\b', rl):
        return 'Final D'
    if re.search(r'\bfinal\s*c\b', rl):
        return 'Final C'
    if re.search(r'\bfinal\s*b\b|consol', rl):
        return 'Consolation'
    if 'semi' in rl or '1/2' in rl:
        return 'Semis'
    if re.search(r'\bfinal\s*a?\b', rl) or 'super' in rl or 'para' in rl:
        return 'Finals'
    if 'prelim' in rl or 'heat' in rl or 'serie' in rl or 'série' in rl or 'qual' in rl:
        return 'Prelims'
    # Hy-Tek raw dumps abbreviate the round to a single letter
    if rl == 'f':
        return 'Finals'
    if rl == 'p':
        return 'Prelims'
    return _safe_str(raw)


def _normalize_age_category(cat):
    """The age category of an Excel row, exactly as the file names it.

    "19 and above" stays "19 and above" and "19+" stays "19+": the site shows
    the meet's own wording. Only a cell that holds nothing but the sex
    ("Men's") is left blank. What a name MEANS (which ages, open or not, the
    same group as another spelling) is worked out by core.age_categories
    wherever the backend needs it — never by rewriting the stored name.
    """
    from core.age_categories import clean_label, _plain
    label = clean_label(_safe_str(cat))
    # "Men's" / "Women's" alone is the sex, which has its own column — it is
    # not an age category (and on a mixed relay it would split one team in two)
    return label if _plain(label) else ''


def _excel_iso_date(raw, dayfirst):
    """'23/05/2026' -> '2026-05-23'. Accepts ISO dates as-is. When the
    printed order is ambiguous, `dayfirst` (inferred per sheet) decides;
    an impossible month flips the interpretation either way."""
    raw = _safe_str(raw)
    if re.match(r'\d{4}-\d{2}-\d{2}', raw):
        return raw[:10]
    m = re.search(r'(\d{1,2})/(\d{1,2})/(\d{4})', raw)
    if not m:
        return ''
    a, b, y = int(m.group(1)), int(m.group(2)), m.group(3)
    day, month = (a, b) if dayfirst else (b, a)
    if month > 12 and day <= 12:
        day, month = month, day
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return ''
    return f'{y}-{month:02d}-{day:02d}'


def _infer_dayfirst(series):
    """Scan a date column: the first value with an unambiguous component
    decides whether dates print day-first (23/05/2026) or month-first."""
    for v in series:
        m = re.search(r'(\d{1,2})/(\d{1,2})/', _safe_str(v))
        if not m:
            continue
        if int(m.group(1)) > 12:
            return True
        if int(m.group(2)) > 12:
            return False
    return False


def _fill_ranks_by_time(meet):
    """Give rank-less results their time-order rank within each event.

    Excel exports often carry no numeric rank (or only medal words for the
    top 3). Rows sharing a time share a rank; explicit ranks are never
    overwritten; DNS/DQ rows keep rank 0.
    """
    for ev in meet.events:
        ok = [r for r in ev.results
              if r.status == 'OK' and r.time_centiseconds > 0]
        order = sorted(ok, key=lambda r: r.time_centiseconds)
        prev_t = None
        prev_rank = 0
        for i, r in enumerate(order, 1):
            rk = prev_rank if r.time_centiseconds == prev_t else i
            if not r.rank:
                r.rank = rk
            prev_t, prev_rank = r.time_centiseconds, rk


def _cell_gender(val):
    """Understand gender cells in English/French/Arabic-latin variants."""
    g = _safe_str(val).upper().rstrip('S')
    if g in ('M', 'MALE', 'H', 'HOMME', 'MEN', "MEN'", 'BOY', 'GARCON', 'GAR\u00c7ON', 'MESSIEUR'):
        return 'M'
    if g in ('F', 'FEMALE', 'FEMME', 'W', 'WOMEN', "WOMEN'", 'GIRL', 'FILLE', 'DAME'):
        return 'F'
    if g in ('X', 'MIXED', 'MIXTE'):
        return 'X'
    return ''


def _fix_header(df):
    """Recover the real header when title rows sit above it.

    If the frame's columns don't contain name+time labels, scan the first
    15 rows for the row that does and re-frame the sheet below it.
    """
    def has_required(columns):
        # a column label is a few words; a sentence that happens to contain
        # "nom" or "result" (a notes sheet) is not a header
        lower = [c for c in (str(c).lower().strip() for c in columns) if len(c) <= 40]
        return (any(k in c for c in lower for k in NAME_CANDIDATES)
                and any(k in c for c in lower for k in TIME_CANDIDATES))

    if has_required(df.columns):
        return df
    for i in range(min(15, len(df))):
        row_vals = [str(v).strip() for v in df.iloc[i].tolist()]
        if has_required(row_vals):
            new_df = df.iloc[i + 1:].reset_index(drop=True)
            new_df.columns = row_vals
            return new_df
    return df


def _parse_excel(file_path, filename=''):
    """Parse Excel/CSV files with pandas.

    Reads EVERY sheet in the workbook and classifies each by its columns:
      - sheets with Team Time / Split Time columns are relay sheets
        (one row per swimmer, 4 rows per team entry)
      - sheets with Name + Time columns are individual result sheets
    Handles standard swim result spreadsheets with columns like:
    Events, Swimmer Name, Time, YoB, Nationality, Gender, Pool,
    Championships Name, Meet City, Meet Country, Date, Round,
    Category, Medal, Classification, Sub-Classification, Club, etc.
    """
    import pandas as pd
    from .base import (
        ParsedMeet, ParsedEvent, ParsedResult,
        parse_time_to_centiseconds, normalize_name,
        normalize_stroke, extract_distance, is_relay_event, normalize_event_name,
        extract_date_and_location, detect_gender,
    )

    ext = os.path.splitext(file_path)[1].lower()
    if ext == '.csv':
        try:
            all_sheets = {'Sheet1': pd.read_csv(file_path)}
        except UnicodeDecodeError:
            all_sheets = {'Sheet1': pd.read_csv(file_path, encoding='latin-1')}
    else:
        all_sheets = pd.read_excel(file_path, sheet_name=None)

    # ---- Classify every sheet by its columns ----
    individual_dfs = []
    relay_dfs = []
    source_row = 0  # global row position across the whole workbook
    for sheet_name, sheet_df in all_sheets.items():
        if sheet_df.empty:
            continue
        sheet_df = _fix_header(sheet_df)
        # Tag every row with its position in the source file, so the special
        # review pick-list can mirror the file's order even after a multi-meet
        # split. Inserted at column 0 so the positional "Split…end" slice in
        # _parse_individual_sheet never picks it up.
        sheet_df.insert(0, '__source_row', range(source_row, source_row + len(sheet_df)))
        source_row += len(sheet_df)
        scols = {str(c).lower().strip(): c for c in sheet_df.columns}
        has_name = _find_column(scols, NAME_CANDIDATES)
        has_team_time = _find_column(scols, ['team time'])
        has_split = _find_column(scols, ['split time', 'split'])
        has_time = _find_column(scols, ['time', 'temps', 'tps', 'finals time', 'result'])
        if has_team_time or (has_split and 'relay' in sheet_name.lower()) or (
                has_name and not has_time and 'relay' in sheet_name.lower()):
            relay_dfs.append(sheet_df)
        elif has_name and has_time:
            individual_dfs.append(sheet_df)
        # sheets with neither shape (notes, legends) are ignored

    if not individual_dfs and not relay_dfs:
        first_df = _fix_header(list(all_sheets.values())[0])
        raise ValueError(
            f'Could not find required columns (name, time) in Excel file. '
            f'Found columns: {list(first_df.columns)}'
        )

    # ---- Check for multi-meet Excel (multiple distinct meets) ----
    # A meet is identified by name + city + date-cluster, so the same
    # championship name held in different cities (or months apart in the same
    # city) is kept as separate meets instead of being merged into one.
    MEET_NAME_CANDIDATES = ['championships name', 'championship', 'meet name', 'meet_name', 'meet', 'competition']
    meets_info, meet_resolver = _collect_excel_meets(
        individual_dfs + relay_dfs, MEET_NAME_CANDIDATES)
    if len(meets_info) > 1:
        return _parse_excel_multi(
            individual_dfs, relay_dfs, meets_info, meet_resolver,
            MEET_NAME_CANDIDATES, filename)

    # ---- Single-meet path (original) ----
    meet = ParsedMeet(source_format='excel')

    # Meta (meet name, city, dates...) comes from the first data sheet
    df = individual_dfs[0] if individual_dfs else relay_dfs[0]
    cols = {str(c).lower().strip(): c for c in df.columns}

    # ---- Map columns ----
    name_col = _find_column(cols, ['swimmer name', 'name', 'nom', 'swimmer', 'nageur', 'athlete'])
    time_col = _find_column(cols, ['time', 'temps', 'tps', 'finals time', 'result'])
    event_col = _find_column(cols, ['event_header', 'event', 'epreuve', 'race', 'épreuve'])
    age_col = _find_column(cols, ['age', 'âge'])
    year_col = _find_column(cols, ['yob', 'year of birth', 'year', 'an', 'lic'])
    dob_col = _find_column(cols, ['date of birth', 'dob', 'birth', 'naissance', 'date de naissance'])
    club_col = _find_column(cols, ['club', 'team', 'équipe'])
    nation_col = _find_column(cols, ['nationality', 'nation', 'nat', 'country', 'pays'])
    gender_col = _find_column(cols, ['gender', 'sex', 'sexe'])
    rank_col = _find_column(cols, ['rank', 'place', 'rg', 'rang', 'pos'])
    points_col = _find_column(cols, ['points', 'pts', 'fina', 'len'])
    round_col = _find_column(cols, ['round', 'tour', 'phase'])
    category_col = _find_column(cols, ['category', 'catégorie', 'cat', 'age group', 'age_group'])
    medal_col = _find_column(cols, ['medal', 'médaille'])
    pool_col = _find_column(cols, ['pool', 'bassin', 'course'])
    meet_name_col = _find_column(cols, MEET_NAME_CANDIDATES)
    meet_city_col = _find_column(cols, ['meet city', 'city', 'ville', 'location', 'lieu'])
    meet_country_col = _find_column(cols, ['meet country'])
    date_col = _find_column(cols, ['date'])
    classification_col = _find_column(cols, ['classification'])
    sub_classification_col = _find_column(cols, ['sub-classification', 'sub classification', 'subclassification'])

    if not name_col or not time_col:
        raise ValueError(
            f'Could not find required columns (name, time) in Excel file. '
            f'Found columns: {list(df.columns)}'
        )

    # ---- Extract meet info from first row ----
    first_row = df.iloc[0] if len(df) > 0 else None
    if first_row is not None:
        if meet_name_col:
            meet.meet_name = _safe_str(first_row[meet_name_col])
        if meet_city_col:
            meet.location = _safe_str(first_row[meet_city_col])
        if pool_col:
            pool_val = _safe_str(first_row[pool_col]).upper()
            if pool_val in ('LCM', 'SCM'):
                meet.pool = pool_val
            elif 'SHORT' in pool_val or '25' in pool_val:
                meet.pool = 'SCM'
            else:
                meet.pool = 'LCM'
        else:
            meet.pool = detect_pool(str(df.to_string()), filename)
        if date_col:
            date_str = _safe_str(first_row[date_col])
            start_date = _weekday_date(date_str)
            end_date = ''
            if not start_date:
                start_date, end_date, _ = extract_date_and_location(date_str)
            meet.date_text = start_date
            if end_date:
                meet.date_end = end_date
            # If single date, check all rows for date range
            if not end_date:
                all_dates = set()
                for _, r in df.iterrows():
                    d = _safe_str(r[date_col])
                    sd = _weekday_date(d) or extract_date_and_location(d)[0]
                    if sd:
                        all_dates.add(sd)
                if all_dates:
                    sorted_dates = sorted(all_dates)
                    meet.date_text = sorted_dates[0]
                    if len(sorted_dates) > 1:
                        meet.date_end = sorted_dates[-1]

    # ---- Parse every individual sheet, row by row ----
    # Group by event name + gender + round + category for proper separation
    events_dict = {}
    for ind_df in individual_dfs:
        _parse_individual_sheet(ind_df, meet, events_dict)

    # Store extra meet metadata for the preview
    # (classification, sub-classification, meet country are used by the import confirm step)
    if first_row is not None:
        if classification_col:
            meet._excel_classification = _first_filled(df, classification_col)
        if sub_classification_col:
            meet._excel_sub_classification = _first_filled(df, sub_classification_col)
        if meet_country_col:
            meet._excel_meet_country = _safe_str(first_row[meet_country_col])

    # ---- Process every relay sheet ----
    for relay_df in relay_dfs:
        _parse_relay_sheet(relay_df, meet, cols_finder=_find_column)

    _fill_ranks_by_time(meet)
    return meet


def _collect_unique_meet_names(dfs, meet_name_candidates):
    """Return ordered unique meet names across all DataFrames.

    Also builds a mapping from every raw name to its canonical form,
    merging near-duplicates like 'Championships' vs 'Championship'.
    Returns (ordered_canonical_names, raw_to_canonical_map).
    """
    from thefuzz import fuzz

    raw_names = []
    for df in dfs:
        cols = {str(c).lower().strip(): c for c in df.columns}
        mn_col = _find_column(cols, meet_name_candidates)
        if not mn_col:
            continue
        for val in df[mn_col]:
            name = _safe_str(val)
            if name and name.lower() != 'nan' and name not in raw_names:
                raw_names.append(name)

    if not raw_names:
        return [], {}

    # Group near-duplicates (ratio >= 90) under the first occurrence
    canonical = []       # ordered list of canonical names
    name_map = {}        # raw_name -> canonical_name
    for name in raw_names:
        merged = False
        for canon in canonical:
            if fuzz.ratio(name.lower(), canon.lower()) >= 98:
                name_map[name] = canon
                merged = True
                break
        if not merged:
            canonical.append(name)
            name_map[name] = name

    return canonical, name_map


# city / date column candidates reused by the multi-meet splitter
_MEET_CITY_CANDS = ['meet city', 'city', 'ville', 'location', 'lieu']
_MEET_DATE_CANDS = ['date']


def _collect_excel_meets(dfs, meet_name_candidates):
    """Identify the distinct meets in a (possibly multi-meet) Excel.

    A meet is keyed by (canonical name, city, date-cluster): the same
    championship name in a different city — or in the same city but more than a
    week apart — is a separate meet, while dates within a week collapse into one
    meet so an ordinary prelims/finals championship stays whole. Falls back to
    name-only grouping when the sheets carry no usable date column (preserves
    the previous behaviour for those files).

    Returns ``(meets, resolver)`` where ``meets`` is an ordered list of
    ``{'key': hashable, 'name': display_name}`` and ``resolver(name, city,
    date)`` maps a row to its meet key (or None).
    """
    import datetime
    from collections import OrderedDict

    canonical_names, name_map = _collect_unique_meet_names(dfs, meet_name_candidates)
    if not canonical_names:
        return [], (lambda *a, **k: None)

    has_date = any(
        _find_column({str(c).lower().strip(): c for c in df.columns}, _MEET_DATE_CANDS)
        for df in dfs
    )
    if not has_date:
        # No dates to split on — keep the legacy name-only grouping.
        meets = [{'key': n, 'name': n} for n in canonical_names]

        def resolver_name(name_raw, city_raw=None, date_val=None):
            return name_map.get(_safe_str(name_raw), _safe_str(name_raw)) or None

        return meets, resolver_name

    # Gather the set of dates seen for each (canonical name, city). Iterate
    # column arrays (not iterrows) so this stays fast on 100k+ row sheets.
    groups = OrderedDict()  # (canon, city_cf) -> set[date]
    for df in dfs:
        cols = {str(c).lower().strip(): c for c in df.columns}
        mn_col = _find_column(cols, meet_name_candidates)
        if not mn_col:
            continue
        city_col = _find_column(cols, _MEET_CITY_CANDS)
        date_col = _find_column(cols, _MEET_DATE_CANDS)
        names = df[mn_col].tolist()
        cities = df[city_col].tolist() if city_col else [None] * len(names)
        dates = df[date_col].tolist() if date_col else [None] * len(names)
        for raw_v, city_v, date_v in zip(names, cities, dates):
            raw = _safe_str(raw_v)
            if not raw or raw.lower() == 'nan':
                continue
            canon = name_map.get(raw, raw)
            city_cf = _safe_str(city_v).casefold() if city_col else ''
            g = groups.setdefault((canon, city_cf), set())
            d = _coerce_date(date_v) if date_col else None
            if d is not None:
                g.add(d)

    GAP = datetime.timedelta(days=7)
    date_key = {}      # (canon, city_cf, date) -> meet key
    group_first = {}   # (canon, city_cf) -> first meet key (date-less rows)
    meets = []
    for (canon, city_cf), dates in groups.items():
        if dates:
            ordered = sorted(dates)
            clusters = [[ordered[0]]]
            for d in ordered[1:]:
                if d - clusters[-1][-1] > GAP:
                    clusters.append([d])
                else:
                    clusters[-1].append(d)
        else:
            clusters = [[]]
        for ci, cluster in enumerate(clusters):
            start = cluster[0] if cluster else None
            key = (canon, city_cf, start.isoformat() if start else f'#{ci}')
            meets.append({'key': key, 'name': canon})
            group_first.setdefault((canon, city_cf), key)
            for d in cluster:
                date_key[(canon, city_cf, d)] = key

    def resolver(name_raw, city_raw=None, date_val=None):
        raw = _safe_str(name_raw)
        if not raw or raw.lower() == 'nan':
            return None
        canon = name_map.get(raw, raw)
        city_cf = _safe_str(city_raw).casefold() if city_raw is not None else ''
        d = _coerce_date(date_val)
        if d is not None:
            k = date_key.get((canon, city_cf, d))
            if k is not None:
                return k
        return group_first.get((canon, city_cf))

    return meets, resolver


def _extract_excel_meet_metadata(meet, df, filename):
    """Set meet-level metadata (date, pool, city, classification) from a DataFrame."""
    from .base import extract_date_and_location

    cols = {str(c).lower().strip(): c for c in df.columns}
    meet_city_col = _find_column(cols, ['meet city', 'city', 'ville', 'location', 'lieu'])
    pool_col = _find_column(cols, ['pool', 'bassin', 'course'])
    date_col = _find_column(cols, ['date'])
    classification_col = _find_column(cols, ['classification'])
    sub_classification_col = _find_column(cols, ['sub-classification', 'sub classification', 'subclassification'])
    meet_country_col = _find_column(cols, ['meet country'])

    first_row = df.iloc[0] if len(df) > 0 else None
    if first_row is None:
        return

    if meet_city_col:
        meet.location = _safe_str(first_row[meet_city_col])
    if pool_col:
        pool_val = _safe_str(first_row[pool_col]).upper()
        if pool_val in ('LCM', 'SCM'):
            meet.pool = pool_val
        elif 'SHORT' in pool_val or '25' in pool_val:
            meet.pool = 'SCM'
        else:
            meet.pool = 'LCM'
    else:
        meet.pool = detect_pool(str(df.head(20).to_string()), filename)
    if date_col:
        date_str = _safe_str(first_row[date_col])
        start_date, end_date, _ = extract_date_and_location(date_str)
        meet.date_text = start_date
        if end_date:
            meet.date_end = end_date
        if not end_date:
            all_dates = set()
            for _, r in df.iterrows():
                d = _safe_str(r[date_col])
                sd, _, _ = extract_date_and_location(d)
                if sd:
                    all_dates.add(sd)
            if all_dates:
                sorted_dates = sorted(all_dates)
                meet.date_text = sorted_dates[0]
                if len(sorted_dates) > 1:
                    meet.date_end = sorted_dates[-1]
        if not meet.date_text:
            # ISO / Excel date cells the text parser can't read (e.g.
            # "2026-07-23 00:00:00") — min date = start, max = end.
            iso = sorted({d.isoformat()
                          for d in (_coerce_date(v) for v in df[date_col].tolist())
                          if d is not None})
            if iso:
                meet.date_text = iso[0]
                if len(iso) > 1:
                    meet.date_end = iso[-1]
    if classification_col:
        meet._excel_classification = _first_filled(df, classification_col)
    if sub_classification_col:
        meet._excel_sub_classification = _first_filled(df, sub_classification_col)
    if meet_country_col:
        meet._excel_meet_country = _safe_str(first_row[meet_country_col])


def _parse_excel_multi(individual_dfs, relay_dfs, meets_info, resolver,
                       meet_name_candidates, filename):
    """Split a multi-meet Excel into separate ParsedMeet objects, one per meet.

    ``meets_info`` is the ordered list of ``{'key', 'name'}`` from
    :func:`_collect_excel_meets` and ``resolver(name, city, date)`` maps each
    row to its meet key.
    """
    from .base import ParsedMeet

    # Precompute each row's meet key once per sheet, so filtering every meet is
    # a cheap vectorised comparison rather than re-resolving per meet.
    def key_series(df):
        import pandas as pd
        cols = {str(c).lower().strip(): c for c in df.columns}
        mn_col = _find_column(cols, meet_name_candidates)
        if not mn_col:
            return None
        city_col = _find_column(cols, _MEET_CITY_CANDS)
        date_col = _find_column(cols, _MEET_DATE_CANDS)
        names = df[mn_col].tolist()
        cities = df[city_col].tolist() if city_col else [None] * len(names)
        dates = df[date_col].tolist() if date_col else [None] * len(names)
        keys = [resolver(n, c, d) for n, c, d in zip(names, cities, dates)]
        return pd.Series(keys, index=df.index)

    ind_keyed = [(df, key_series(df)) for df in individual_dfs]
    relay_keyed = [(df, key_series(df)) for df in relay_dfs]

    meets = []
    for info in meets_info:
        mk = info['key']
        meet = ParsedMeet(source_format='excel')
        meet.meet_name = info['name']
        events_dict = {}
        metadata_set = False

        for ind_df, ks in ind_keyed:
            if ks is None:
                continue
            filtered = ind_df[ks == mk].reset_index(drop=True)
            if filtered.empty:
                continue
            if not metadata_set:
                _extract_excel_meet_metadata(meet, filtered, filename)
                metadata_set = True
            _parse_individual_sheet(filtered, meet, events_dict)

        for relay_df, ks in relay_keyed:
            if ks is None:
                continue
            filtered = relay_df[ks == mk].reset_index(drop=True)
            if not filtered.empty:
                _parse_relay_sheet(filtered, meet, cols_finder=_find_column)

        _fill_ranks_by_time(meet)
        meets.append(meet)

    return meets


def _parse_individual_sheet(df, meet, events_dict):
    """Parse one individual-results sheet into meet.events.

    Reads each cell defensively: times may be text, Excel time cells,
    timedeltas or numbers; ranks may carry suffixes ("1er"); DQ/DNS/NT
    cells are recognized and skipped. Relay events that appear in an
    individual sheet (rows holding the team name) are kept as relay
    entries with the team stored as the club.
    """
    import pandas as pd
    from .base import (
        ParsedEvent, ParsedResult,
        parse_time_to_centiseconds, normalize_name,
        normalize_stroke, extract_distance, is_relay_event, detect_gender,
    )

    cols = {str(c).lower().strip(): c for c in df.columns}
    name_col = _find_column(cols, NAME_CANDIDATES)
    time_col = _find_column(cols, ['time', 'temps', 'tps', 'finals time', 'result'])
    event_col = _find_column(cols, ['event_header', 'event', 'epreuve', 'race', 'épreuve'])
    age_col = _find_column(cols, ['age', 'âge'])
    year_col = _find_column(cols, ['yob', 'year of birth', 'year', 'an', 'lic'])
    dob_col = _find_column(cols, ['date of birth', 'dob', 'birth', 'naissance', 'date de naissance'])
    club_col = _find_column(cols, ['club', 'team', 'équipe'])
    nation_col = _find_column(cols, ['nationality', 'nation', 'nat', 'country', 'pays'])
    gender_col = _find_column(cols, ['gender', 'sex', 'sexe'])
    rank_col = _find_column(cols, ['rank', 'place', 'rg', 'rang', 'pos'])
    status_col = _find_column(cols, ['status', 'statut'])
    points_col = _find_column(cols, ['points', 'pts', 'fina', 'len'])
    round_col = _find_column(cols, ['round', 'tour', 'phase'])
    category_col = _find_column(cols, ['category', 'catégorie', 'cat', 'age group', 'age_group'])
    distance_col = _find_column(cols, ['distance'])
    stroke_col = _find_column(cols, ['stroke', 'nage'])
    session_date_col = _find_column(cols, ['date', 'session date'])
    # Reaction time ("Reaction Time", "RT", "R.T."). Found before guarding
    # time_col: a sheet whose only time-ish header is "Reaction Time" must
    # not read reaction times as swim times.
    rt_col = _find_column(cols, ['reaction time', 'reaction', 'r.t.']) or cols.get('rt')
    if rt_col is not None and time_col == rt_col:
        non_rt = {k: v for k, v in cols.items() if v != rt_col}
        time_col = _find_column(non_rt, ['time', 'temps', 'tps', 'finals time', 'result'])
    if not name_col or not time_col:
        return

    # Splits can span several columns. A 200 might carry two 100 splits, or
    # four 50 splits, one per column, starting at the "Split" column and
    # running to the end of the row. Duplicate/blank headers to the right of
    # "Split" are renamed by pandas (Split.1, Unnamed: N…), so collect them by
    # position rather than by name. Cells that don't read as a time are
    # dropped, so a stray trailing column can't masquerade as a split.
    split_col = _find_column(cols, ['split time', 'split'])
    split_cols = []
    if split_col is not None:
        col_list = list(df.columns)
        try:
            start = col_list.index(split_col)
            split_cols = col_list[start:]
        except ValueError:
            split_cols = [split_col]

    dayfirst = _infer_dayfirst(df[session_date_col]) if session_date_col else False

    for _, row in df.iterrows():
        event_name = _safe_str(row[event_col]) if event_col else 'Unknown Event'
        if not event_name or event_name.lower() == 'nan':
            continue
        relay = is_relay_event(event_name)

        raw_round = _safe_str(row[round_col]) if round_col else ''
        round_type = _excel_round(raw_round)

        raw_category = _safe_str(row[category_col]) if category_col else ''
        category = _normalize_age_category(raw_category)
        # "Para Final" is a separate podium, not part of the open final —
        # keep its swimmers in their own category grouping.
        if 'para' in raw_round.lower() and not category:
            category = 'Para'

        # Gender: explicit column first, then category text.
        # For mixed events (category or event name says "mixed"), force 'X'
        # — the gender column holds the individual swimmer's sex, not the
        # event's gender.
        is_mixed = 'mixed' in raw_category.lower() or 'mixte' in raw_category.lower() or 'mixed' in event_name.lower()
        if is_mixed:
            gender = 'X'
        else:
            gender = _cell_gender(row[gender_col]) if gender_col else ''
            if not gender and raw_category:
                gender = detect_gender(raw_category)
            if not gender:
                gender = detect_gender(event_name)

        # Event grouping key: event + gender + round + category
        event_key = f'{event_name}|{gender}|{round_type}|{category}'

        if event_key not in events_dict:
            # Dedicated Distance/Stroke columns (Hy-Tek exports) beat
            # whatever we can guess from the event title
            distance = _cell_int(row[distance_col]) if distance_col else 0
            stroke = _safe_str(row[stroke_col]) if stroke_col else ''
            if stroke.lower() == 'nan':
                stroke = ''
            # Per-event date from the Date/Session column (scrape exports include it)
            row_date = ''
            if session_date_col:
                raw_date = _safe_str(row[session_date_col])
                if raw_date and raw_date.lower() != 'nan':
                    row_date = _excel_iso_date(raw_date, dayfirst)
            parsed_event = ParsedEvent(
                event_name=event_name,
                distance=distance or extract_distance(event_name),
                stroke=normalize_stroke(stroke) if stroke else normalize_stroke(event_name),
                gender=gender,
                round_type=round_type,
                age_group=category,
                date_text=row_date,
            )
            events_dict[event_key] = parsed_event
            meet.events.append(parsed_event)
        else:
            # Update date_text on existing event if this row has a date
            if session_date_col and not events_dict[event_key].date_text:
                raw_date = _safe_str(row[session_date_col])
                if raw_date and raw_date.lower() != 'nan':
                    events_dict[event_key].date_text = _excel_iso_date(
                        raw_date, dayfirst)

        # ---- Parse result cells ----
        time_val = _cell_time_str(row[time_col])
        # Marked rows are imported as the file has them: an H.C. swim keeps
        # its time, a forfeit / disqualification / abandon keeps its wording.
        # Only a row with neither a time nor a mark is skipped.
        status = _row_status(
            bool(time_val), row[time_col],
            row[rank_col] if rank_col else None,
            row[status_col] if status_col else None)
        if not status:
            continue
        if not time_val:
            time_cs = 0
        else:
            time_cs = parse_time_to_centiseconds(time_val)
            if time_cs <= 0:
                continue

        raw_name = _safe_str(row[name_col])
        if relay and (not raw_name or raw_name.lower() == 'nan') and club_col:
            # Hy-Tek relay exports leave Name empty — the squad is the Team
            raw_name = _safe_str(row[club_col])
        if not raw_name or raw_name.lower() == 'nan':
            continue
        # Relay rows in individual sheets carry the team name — keep as-is
        name = raw_name if relay else normalize_name(raw_name)
        if not name or len(name) < 2:
            continue

        result = ParsedResult(
            swimmer_name=name,
            time_text=time_val,
            time_centiseconds=time_cs,
            event_name=event_name,
            gender=gender,
            round_type=round_type,
            age_group=category,
            status=status,
        )
        if '__source_row' in df.columns:
            result.source_order = int(row['__source_row'])

        # Optional cells, each read tolerantly
        if age_col:
            age = _cell_int(row[age_col])
            if age and 4 < age < 100:
                result.age = age
        if dob_col:
            dob_val = _cell_dob(row[dob_col])
            if dob_val:
                result.date_of_birth = dob_val
                result.birth_year = int(dob_val[:4])
        if not result.birth_year and year_col:
            by = _cell_int(row[year_col])
            if by and 1900 < by < 2100:
                result.birth_year = by
        if club_col:
            club = _safe_str(row[club_col])
            if club and club.lower() != 'nan':
                result.club = club
        if relay and not result.club:
            result.club = name  # relay team doubles as the club
        if nation_col:
            nat = _safe_str(row[nation_col]).upper()
            if nat and nat != 'NAN':
                result.nationality_code = nat
        if rank_col:
            rank = _cell_rank(row[rank_col])
            if rank:
                result.rank = rank
        if points_col:
            pts = _cell_int(row[points_col])
            if pts and 0 < pts <= 1200:
                result.fina_points = pts
        if rt_col is not None and not relay:
            rt = _cell_reaction_time(row[rt_col])
            if rt:
                result.reaction_time = rt

        # Collect the per-segment splits, in column order, as bare time
        # strings. confirm_import infers each segment's distance by dividing
        # the event distance evenly across the split count (two cells over
        # 200m → 100/200, four → 50/100/150/200). Relay rows carry leg names
        # in split_times instead, so only individual rows read these columns.
        if split_cols and not relay:
            seg_splits = []
            for sc in split_cols:
                seg = _cell_time_str(row[sc])
                if seg:
                    seg_splits.append(seg)
            if seg_splits:
                result.split_times = seg_splits

        events_dict[event_key].results.append(result)


def _parse_relay_sheet(relay_df, meet, cols_finder):
    """Parse a relay sheet and append relay events to the meet.

    Relay sheets have one row per swimmer (4 rows per team entry).
    Columns: Events, Team Time, Team Name, Swimmer Name, Split Time,
    YoB, Nationality, Gender, Round, Category, Medal, etc.
    """
    import pandas as pd
    from .base import (
        ParsedEvent, ParsedResult,
        parse_time_to_centiseconds, normalize_name,
        normalize_stroke, extract_distance, detect_gender,
    )

    rcols = {str(c).lower().strip(): c for c in relay_df.columns}

    event_col = cols_finder(rcols, ['event', 'epreuve'])
    team_time_col = cols_finder(rcols, ['team time'])
    team_name_col = cols_finder(rcols, ['team name', 'team'])
    name_col = cols_finder(rcols, ['swimmer name', 'name', 'swimmer'])
    split_col = cols_finder(rcols, ['split time', 'split'])
    nation_col = cols_finder(rcols, ['nationality', 'nat'])
    gender_col = cols_finder(rcols, ['gender', 'sex'])
    round_col = cols_finder(rcols, ['round'])
    category_col = cols_finder(rcols, ['category'])
    rank_col = cols_finder(rcols, ['rank', 'place', 'medal', 'médaille'])
    status_col = cols_finder(rcols, ['status', 'statut'])
    relay_kind_col = rcols.get('relay') or rcols.get('type')  # "Men's" / "Women's" / "Mixed"
    order_col = cols_finder(rcols, ['relay order', 'order', 'leg'])
    date_col = cols_finder(rcols, ['date', 'session date'])

    if not event_col:
        return
    dayfirst = _infer_dayfirst(relay_df[date_col]) if date_col else False

    # Group relay rows by event + team time (each team = 4 consecutive rows with same team time)
    events_dict = {}
    # Legs per team, kept as (relay_order, file_order, "Name split") so the
    # "Relay Order" column — the swimmer's leg number — decides the final
    # order (first leg drives the first-leg-counts-as-individual rule).
    team_legs = {}

    for _, row in relay_df.iterrows():
        event_name = _safe_str(row[event_col])
        if not event_name or event_name.lower() == 'nan':
            continue

        team_time_str = _cell_time_str(row[team_time_col]) if team_time_col else ''
        team_name = _safe_str(row[team_name_col]) if team_name_col else ''
        if team_name.lower() == 'nan':
            team_name = ''
        round_type = _excel_round(row[round_col]) if round_col else ''

        raw_category = _safe_str(row[category_col]) if category_col else ''
        category = _normalize_age_category(raw_category)

        # Gender: check for mixed first (relay column, category, or event name).
        # The gender column holds the individual swimmer's sex, which must
        # NOT override 'X' for mixed relay events.
        relay_kind = _safe_str(row[relay_kind_col]) if relay_kind_col else ''
        is_mixed = ('mixed' in raw_category.lower() or 'mixte' in raw_category.lower()
                    or 'mixed' in relay_kind.lower() or 'mixte' in relay_kind.lower()
                    or 'mixed' in event_name.lower())
        if is_mixed:
            gender = 'X'
        else:
            gender = ''
            if relay_kind_col:
                # The Type column ("Men's"/"Women's") names the relay's
                # gender; the Gender column is the individual leg swimmer's
                # sex, so it only serves as a fallback.
                gender = _cell_gender(row[relay_kind_col]) or detect_gender(relay_kind)
            if not gender and gender_col:
                gender = _cell_gender(row[gender_col])
            if not gender and raw_category:
                gender = detect_gender(raw_category)
            if not gender and relay_kind_col:
                gender = detect_gender(relay_kind)
            if not gender:
                gender = detect_gender(event_name)

        # Event key for relay: event + gender + round + CATEGORY so each
        # age category keeps its own relay classement
        team_key = f'{event_name}|{team_name}|{team_time_str}|{category}'
        event_key = f'{event_name}|{gender}|{round_type}|{category}'

        if event_key not in events_dict:
            distance = extract_distance(event_name)
            stroke = normalize_stroke(event_name)
            row_date = _excel_iso_date(row[date_col], dayfirst) if date_col else ''
            parsed_event = ParsedEvent(
                event_name=event_name,
                distance=distance,
                stroke=stroke,
                gender=gender,
                round_type=round_type,
                age_group=category,
                date_text=row_date,
                # Everything on a Relay sheet IS a relay, whatever the name
                # ("10×50 M Freestyle", "3000 M Team") — without this flag
                # the team rows get treated as individual swimmers.
                is_relay=True,
            )
            events_dict[event_key] = {'event': parsed_event, 'teams': {}}
            meet.events.append(parsed_event)

        ev_data = events_dict[event_key]

        # Create team result if we haven't seen this team yet
        if team_key not in ev_data['teams']:
            if not team_name and not team_time_str:
                continue  # nothing identifying a team on this row
            team_time_cs = parse_time_to_centiseconds(team_time_str)
            # a relay marked H.C., disqualified or forfeited is imported too
            team_status = _row_status(
                team_time_cs > 0, row[team_time_col] if team_time_col else None,
                row[rank_col] if rank_col else None,
                row[status_col] if status_col else None)
            if not team_status:
                continue  # no time and no mark: nothing to import
            team_result = ParsedResult(
                swimmer_name=team_name,
                time_text=team_time_str,
                time_centiseconds=team_time_cs,
                event_name=event_name,
                gender=gender,
                round_type=round_type,
                age_group=category,
                club=team_name,
                status=team_status,
            )
            if nation_col:
                nat = _safe_str(row[nation_col]).upper()
                if nat and nat != 'NAN':
                    team_result.nationality_code = nat
            if rank_col:
                rank = _cell_rank(row[rank_col])
                if rank:
                    team_result.rank = rank
            ev_data['teams'][team_key] = team_result
            ev_data['event'].results.append(team_result)

        # Store swimmer split info in the team result's split_times
        swimmer_name = normalize_name(_safe_str(row[name_col])) if name_col else ''
        split_time = _cell_time_str(row[split_col]) if split_col else ''

        if swimmer_name:
            leg_order = 0
            if order_col is not None:
                try:
                    if not pd.isna(row[order_col]):
                        leg_order = int(float(row[order_col]))
                except (TypeError, ValueError):
                    leg_order = 0
            legs = team_legs.setdefault((event_key, team_key), [])
            legs.append((
                leg_order or len(legs) + 1,
                len(legs),
                f'{swimmer_name} {split_time}' if split_time else swimmer_name,
            ))

    # Write each team's legs in true leg order (file order breaks ties)
    for (ek, tk), legs in team_legs.items():
        legs.sort(key=lambda leg: (leg[0], leg[1]))
        team = events_dict[ek]['teams'][tk]
        team.split_times = [s for _, _, s in legs]
        # Keep the true leg numbers: a partial-legs file may start at leg 3,
        # whose flying-start split must not count as an individual time.
        team.relay_leg_orders = [o for o, _, _ in legs]


def _safe_str(val):
    """Convert a value to string, handling NaN and None."""
    import pandas as pd
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ''
    return str(val).strip()


@functools.lru_cache(maxsize=8192)
def _coerce_date(val):
    """Best-effort parse of a date cell into a datetime.date (or None).

    Handles Excel date cells (pandas Timestamps), ISO strings and the
    DD/MM/YYYY day-first strings common in these sheets. Memoized because it's
    called once per row over 100k+ row sheets but only sees a handful of
    distinct dates — re-parsing each string is otherwise the parse's hotspot.
    """
    import datetime
    import pandas as pd
    if val is None:
        return None
    try:
        if pd.isna(val):  # float NaN or pd.NaT (NaT subclasses datetime!)
            return None
    except (TypeError, ValueError):
        pass
    # Excel date cells arrive as datetime/Timestamp — use them directly (also
    # avoids the dayfirst parse warning on ISO strings).
    if isinstance(val, (datetime.datetime, datetime.date)):
        return val.date() if isinstance(val, datetime.datetime) else val
    if isinstance(val, pd.Timestamp):
        return val.date()
    s = str(val).strip()
    if not s:
        return None
    # ISO "YYYY-MM-DD..." is unambiguous; anything else is treated day-first.
    iso = bool(re.match(r'^\d{4}-\d{1,2}-\d{1,2}', s))
    try:
        ts = pd.to_datetime(s, errors='coerce', dayfirst=not iso)
    except Exception:
        return None
    if ts is None or pd.isna(ts):
        return None
    try:
        return ts.date()
    except Exception:
        return None


def _first_filled(df, col):
    """First non-empty value in a column (the first row is often blank for
    columns people fill in further down the sheet)."""
    for v in df[col]:
        t = _safe_str(v)
        if t and t.lower() not in ('nan', 'none', 'nat'):
            return t
    return ''


def _find_column(cols_map, candidates):
    """Find a column by trying multiple name candidates.

    Exact header matches win over substring hits: Hy-Tek exports have
    both "Event #" and "Event" (want "Event"), and both "Seed Time" and
    "Finals Time" (want "Finals Time", not whichever contains "time"
    first).
    """
    for candidate in candidates:
        if candidate in cols_map:
            return cols_map[candidate]
    for candidate in candidates:
        for col_lower, col_original in cols_map.items():
            if candidate in col_lower:
                return col_original
    return None
