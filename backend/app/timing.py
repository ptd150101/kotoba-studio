"""Canonical token timing and cue construction shared by the processing pipeline.

Seconds remain the public API unit for existing lessons. New tokens additionally carry
character offsets and an explicit alignment status; old timing arrays remain readable.
"""
from __future__ import annotations

import re
import math
import unicodedata
from difflib import SequenceMatcher

RUBY = re.compile(r'([々〆〇ヶ一-龯]+)\[([^\[\]]+)\]')
PUNCT = set('。、！？!?，, .\n')


def plain_with_offsets(ruby: str) -> tuple[str, list[int]]:
    clean, ends = [], []
    cursor = 0
    for match in RUBY.finditer(ruby):
        for pos in range(cursor, match.start()):
            clean.append(ruby[pos]); ends.append(pos + 1)
        for pos in range(match.start(), match.start() + len(match.group(1))):
            clean.append(ruby[pos]); ends.append(match.end()) if pos == match.start() + len(match.group(1)) - 1 else ends.append(pos + 1)
        cursor = match.end()
    for pos in range(cursor, len(ruby)):
        clean.append(ruby[pos]); ends.append(pos + 1)
    return ''.join(clean), ends


def normalized(text: str) -> str:
    return ''.join(c for c in unicodedata.normalize('NFKC', text) if not unicodedata.category(c).startswith('P') and not c.isspace())


def subtitle_pages(source: str, limit: int = 21) -> list[dict]:
    """Mirror the web player's subtitlePages boundary policy for ASS export."""
    atoms = re.findall(r'[々〆〇ヶ一-龯]+\[[^\[\]]+\]|.', source, re.S)
    def size(atom):
        return len(plain_with_offsets(atom)[0])
    pages = []
    cursor = offset = 0
    minimum = max(3, limit // 4)
    while cursor < len(atoms):
        total = sum(map(size, atoms[cursor:]))
        count, best, score, punctuation_cut = 0, cursor + 1, float('-inf'), False
        for i in range(cursor, len(atoms)):
            count += size(atoms[i])
            if count > limit:
                break
            ending = plain_with_offsets(atoms[i])[0]
            if re.search(r'[。！？!?]$', ending) and i < len(atoms) - 1:
                best = i + 1
                punctuation_cut = True
                break
            remaining = total - count
            if re.search(r'[、，,]$', ending) and count >= 8 and remaining >= 5:
                best = i + 1
                punctuation_cut = True
                break
            if 0 < remaining < minimum:
                continue
            semantic = 8 if re.search(r'[、，,]$', ending) else 3 if re.search(r'[はがをにでとへもねよ]$', ending) else 0
            value = semantic - abs(count - min(limit, total / 2)) * .4
            if count >= min(minimum, limit / 2) and value > score:
                score, best = value, i + 1
        stop = best if punctuation_cut or total > limit else len(atoms)
        part = ''.join(atoms[cursor:stop])
        length = sum(map(size, atoms[cursor:stop]))
        pages.append({'japanese': part, 'char_start': offset, 'char_end': offset + length})
        cursor, offset = stop, offset + length
    return pages or [{'japanese': source, 'char_start': 0, 'char_end': 0}]


def display_cues(source: str, start: float, end: float, timing: list[dict]) -> list[dict]:
    """Use the same text pages as web and word timing for each exported cue."""
    pages = subtitle_pages(source)
    length = max(1, pages[-1]['char_end'])
    boundaries = [start]
    for page in pages[:-1]:
        next_start = next((t['start'] for t in timing if t.get('char_start', -1) >= page['char_end']), None)
        estimate = next_start if next_start is not None else start + (end - start) * page['char_end'] / length
        boundaries.append(min(end, max(boundaries[-1] + .01, estimate)))
    boundaries.append(end)
    result = []
    for index, page in enumerate(pages):
        left, right = page['char_start'], page['char_end']
        words = [{**t, 'char_start': max(0, t['char_start'] - left),
                  'char_end': min(right, t['char_end']) - left}
                 for t in timing if t.get('char_start') is not None and
                 t.get('char_end') is not None and left <= t['char_start'] and t['char_end'] <= right]
        result.append({'japanese': page['japanese'], 'start': boundaries[index],
                       'end': boundaries[index + 1], 'timing': words})
    return result


def map_tokens(ruby: str, raw: list[dict], offset: float, audio_end: float) -> list[dict]:
    clean, _ = plain_with_offsets(ruby)
    # Normalize one source character at a time so offsets survive width changes.
    indexed = [(c, i) for i, ch in enumerate(clean) for c in normalized(ch)]
    source = ''.join(c for c, _ in indexed)
    cursor = 0
    result = []
    for token in raw:
        token_text = str(token['text'])
        target = normalized(token_text)
        begin = source.find(target, cursor) if target else -1
        status = 'aligned'
        if begin < 0 and target:
            # Local monotonic match tolerates one omitted or substituted character.
            choices = [(SequenceMatcher(None, target, source[i:i+len(target)]).ratio(), i)
                       for i in range(cursor, min(len(source)-len(target)+1, cursor+12))]
            score, begin = max(choices, default=(0, -1))
            if score < .75:
                begin = -1
            else:
                status = 'partial'
        start = round(offset + float(token['start_time']), 3)
        end = round(offset + float(token['end_time']), 3)
        if not math.isfinite(start) or not math.isfinite(end) or end <= start or start < offset - .1 or end > audio_end + .1:
            continue
        if begin < 0:
            result.append({'text':token_text,'start':start,'end':end,'status':'unaligned'})
            continue
        cursor = begin + len(target)
        result.append({'text':token_text,'start':start,'end':end,
                       'char_start':indexed[begin][1], 'char_end':indexed[cursor-1][1]+1,
                       'status':status})
    return result


def timing_quality(ruby: str, start: float, end: float, tokens: list[dict]) -> str:
    """Reject unsafe timing and distinguish partial text coverage from valid alignment."""
    clean, _ = plain_with_offsets(ruby)
    if not math.isfinite(start) or not math.isfinite(end) or end <= start or not tokens:
        return 'failed'
    previous_start = start
    previous_end = start
    previous_char = 0
    covered = set()
    partial = False
    for token in tokens:
        a, b = token.get('start'), token.get('end')
        if (not isinstance(a, (int, float)) or not isinstance(b, (int, float))
                or not math.isfinite(a) or not math.isfinite(b)
                or a < start - .1 or b > end + .1 or b <= a or a < previous_start - .01):
            return 'failed'
        previous_start = a
        if a < previous_end - .1:
            partial = True
        previous_end = max(previous_end, b)
        if token.get('status') not in ('aligned', 'partial'):
            partial = True
            continue
        left, right = token.get('char_start'), token.get('char_end')
        if (not isinstance(left, int) or not isinstance(right, int)
                or left < previous_char or left < 0 or right <= left or right > len(clean)):
            return 'failed'
        expected = normalized(clean[left:right])
        actual = normalized(str(token.get('text', '')))
        if not actual or (token.get('status') == 'aligned' and actual != expected):
            return 'failed'
        if token.get('status') == 'partial' and SequenceMatcher(None, actual, expected).ratio() < .75:
            return 'failed'
        previous_char = right
        covered.update(range(left, right))
        partial |= token.get('status') == 'partial'
    spoken = {i for i, char in enumerate(clean) if normalized(char)}
    if not covered:
        return 'failed'
    return 'partial' if partial or not spoken.issubset(covered) else 'aligned'


def split_aligned(ruby: str, start: float, end: float, tokens: list[dict], max_chars: int = 21) -> list[dict]:
    clean, ends = plain_with_offsets(ruby)
    valid = [t for t in tokens if t.get('status') in ('aligned','partial') and 'char_end' in t]
    if not valid:
        return [{'japanese':ruby,'start':start,'end':end,'timing':tokens}]
    # A cue boundary must be after an aligned word and must not bisect a Ruby span.
    cuts = []
    group_start = 0
    ruby_boundaries = [(len(plain_with_offsets(ruby[:m.start()])[0]),
                        len(plain_with_offsets(ruby[:m.start()])[0])+len(m.group(1))) for m in RUBY.finditer(ruby)]
    for index, token in enumerate(valid[:-1]):
        next_token = valid[index+1]
        length = token['char_end'] - valid[group_start]['char_start']
        gap = next_token['start'] - token['end']
        punctuation = clean[token['char_end']:next_token['char_start']]
        safe = not any(a < next_token['char_start'] < b for a,b in ruby_boundaries)
        sentence_end = any(c in '。！？!?' for c in punctuation)
        if safe and (sentence_end or (length >= max_chars or (length >= 8 and (gap >= .55 or any(c in '、，,' for c in punctuation))))) and (sentence_end or len(clean)-token['char_end'] >= 5):
            cuts.append(index+1)
            group_start = index+1
    groups = []
    left = 0
    for cut in cuts + [len(valid)]:
        groups.append(valid[left:cut]); left = cut
    output=[]
    ruby_start=0
    clean_start=0
    for index, group in enumerate(groups):
        next_clean = groups[index+1][0]['char_start'] if index+1<len(groups) else len(clean)
        ruby_end = ends[next_clean-1] if next_clean else 0
        subset = [{**t,'char_start':t['char_start']-clean_start,
                   'char_end':t['char_end']-clean_start} for t in group]
        cue_start = max(start, group[0]['start'] - .08, output[-1]['end'] if output else start)
        cue_end = min(end, group[-1]['end'] + .12)
        if index+1<len(groups):
            cue_end = min(cue_end, groups[index+1][0]['start'])
        subset.extend(t for t in tokens if t.get('status') == 'unaligned' and
                      cue_start <= t['start'] < cue_end and t['end']<=cue_end+.1)
        subset.sort(key=lambda t:t['start'])
        output.append({'japanese':ruby[ruby_start:ruby_end], 'start':round(cue_start,3),
                       'end':round(max(cue_start+.01,cue_end),3), 'timing':subset})
        ruby_start=ruby_end
        clean_start=next_clean
    for token in (t for t in tokens if t.get('status') == 'unaligned'):
        if not any(token in cue['timing'] for cue in output):
            nearest=min(output,key=lambda cue:abs((cue['start']+cue['end'])/2-token['start']))
            if token['start']>=nearest['start']-.1 and token['end']<=nearest['end']+.1:
                nearest['timing'].append(token)
                nearest['timing'].sort(key=lambda t:t['start'])
    return output


def translation_parts(parts: list[dict], translation: str) -> list[str]:
    """Display an old segment's translation alongside its shorter Japanese cues."""
    if len(parts) <= 1:
        return [translation]
    words = translation.split()
    if not words:
        return [''] * len(parts)
    lengths = [len(plain_with_offsets(part['japanese'])[0]) for part in parts]
    total = sum(lengths) or 1
    cursor = offset = 0
    result = []
    for index, part in enumerate(parts[:-1]):
        offset += lengths[index]
        remaining = len(parts) - index - 1
        minimum = min(len(words), cursor + 1)
        maximum = max(minimum, len(words) - remaining)
        target = max(minimum, min(maximum, round(len(words) * offset / total)))
        ending = plain_with_offsets(part['japanese'])[0].rstrip()
        punctuation = r'[.!?。！？]$' if ending.endswith(tuple('。！？!?')) else r'[,;:]$' if ending.endswith(tuple('、，,')) else None
        stops = [i for i in range(minimum, maximum + 1) if punctuation and re.search(punctuation, words[i-1])]
        cut = min(stops, key=lambda i: abs(i-target)) if stops else target
        result.append(' '.join(words[cursor:cut]))
        cursor = cut
    result.append(' '.join(words[cursor:]))
    return result


def deduplicate_overlap(segments: list[dict]) -> list[dict]:
    result=[]
    for segment in sorted(segments,key=lambda s:(s['start'],s['end'])):
        text=normalized(plain_with_offsets(segment['japanese'])[0])
        duplicate=next((old for old in result[-4:] if text and segment.get('speaker','')==old.get('speaker','')
                        and text==normalized(plain_with_offsets(old['japanese'])[0])
                        and min(segment['end'],old['end'])-max(segment['start'],old['start'])
                        > .6*min(segment['end']-segment['start'],old['end']-old['start'])),None)
        if duplicate is None:
            result.append(segment)
        elif len([t for t in segment['timing'] if t.get('status')=='aligned']) > len([t for t in duplicate['timing'] if t.get('status')=='aligned']):
            result[result.index(duplicate)] = segment
    return sorted(result,key=lambda s:s['start'])


def renderable_timing(ruby: str, start: float, end: float, tokens: list[dict], status: str) -> list[dict]:
    if status in ('failed', 'stale', 'unaligned'):
        return []
    if status == 'legacy' and tokens:
        try:
            tokens = map_tokens(ruby, [{'text': t['text'], 'start_time': t['start']-start,
                                        'end_time': t['end']-start} for t in tokens], start, end)
        except (KeyError, TypeError, ValueError):
            return []
    if timing_quality(ruby, start, end, tokens) not in ('aligned', 'partial'):
        return []
    clean, _ = plain_with_offsets(ruby)
    return [t for t in tokens if t.get('status') in ('aligned', 'partial')
            and normalized(clean[t['char_start']:t['char_end']]) == normalized(t['text'])]


def trim_duplicate_prefix(previous: list[dict], ruby: str, tokens: list[dict]):
    """Trim only an exactly repeated, time-overlapping prefix on a safe Ruby boundary."""
    clean, ends=plain_with_offsets(ruby)
    left=[t for t in previous if t.get('status')=='aligned']
    right=[t for t in tokens if t.get('status')=='aligned']
    if not left or not right or right[0]['char_start']!=0:
        return ruby,tokens
    def same(a,b):
        overlap=min(a['end'],b['end'])-max(a['start'],b['start'])
        return normalized(a['text'])==normalized(b['text']) and overlap>.5*min(a['end']-a['start'],b['end']-b['start'])
    for count in range(min(len(left),len(right)),0,-1):
        if not all(same(a,b) for a,b in zip(left[-count:],right[:count])):
            continue
        cut=right[count-1]['char_end']
        if any(t.get('status')!='aligned' and t['start']<right[count-1]['end'] for t in tokens):
            continue
        if count<len(right):
            cut=right[count]['char_start']
        if any(a<cut<b for a,b in [(len(plain_with_offsets(ruby[:m.start()])[0]),len(plain_with_offsets(ruby[:m.start()])[0])+len(m.group(1))) for m in RUBY.finditer(ruby)]):
            continue
        if normalized(clean[:right[count-1]['char_end']]) != normalized(''.join(t['text'] for t in right[:count])):
            continue
        if normalized(clean[right[count-1]['char_end']:cut]):
            continue
        if count==len(right) and normalized(clean[cut:]):
            continue
        if count==len(right):
            return '',[]
        retained=[{**t,'char_start':t['char_start']-cut,'char_end':t['char_end']-cut}
                  if 'char_start' in t else t for t in tokens if t not in right[:count]]
        return ruby[ends[cut-1]:],retained
    return ruby,tokens
# >>> rust-anything: timing-rs is on. `rust-anything disable ../rust/timing-rs` removes this block.
def _rust_anything_timing_rs():
    import importlib, os, sys
    mode = os.environ.get("RUST_ANYTHING_MODE")
    if mode == "old" or os.environ.get("RUST_ANYTHING_UNIT_TIMING") == "original":
        return
    at = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../rust/timing-rs/python"))
    sys.path.insert(0, at)
    try:
        native = importlib.import_module("timing_rs")
    except ImportError:
        if mode == "new":
            raise
        return
    finally:
        sys.path.remove(at)
    original = globals()["subtitle_pages"]
    def native_pages(source: str, limit: int = 21) -> list[dict]:
        # PyO3 String/i64 cannot represent every Python str/int.
        if type(source) is not str or type(limit) is not int or not -(2**63) <= limit < 2**63:
            return original(source, limit)
        try:
            return native.subtitle_pages(source, limit)
        except (UnicodeError, TypeError, OverflowError):
            return original(source, limit)
    globals()["subtitle_pages"] = native_pages


_rust_anything_timing_rs()
del _rust_anything_timing_rs
# <<< rust-anything: timing-rs
