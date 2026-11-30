"""Non-destructive conversion of old, oversized subtitle cues."""
import re

from .worker_local import clean_ruby, split_subtitle


def compact(segments):
    result = []
    changed = 0
    for segment in segments:
        parts = split_subtitle(segment['japanese'], segment['start'], segment['end'])
        if len(parts) == 1:
            result.append(segment)
            continue
        changed += 1
        translations = [s.strip() for s in re.findall(r'[^.!?…。！？]+[.!?…。！？]*', segment['vietnamese']) if s.strip()]
        exact_translation = len(translations) == len(parts)
        tokens = segment.get('timing') or []
        valid_timing = ''.join(str(t.get('text', '')) for t in tokens) == clean_ruby(segment['japanese'])
        token_index = 0
        for index, (japanese, estimated_start, estimated_end) in enumerate(parts):
            plain = clean_ruby(japanese)
            part_tokens = []
            # Use aligned words only if they form the exact original transcript.
            if valid_timing:
                length = len(plain)
                while token_index < len(tokens) and length > 0:
                    token = tokens[token_index]
                    token_length = len(str(token['text']))
                    if token_length > length:
                        break
                    part_tokens.append(token)
                    token_index += 1
                    length -= token_length
                if length:
                    part_tokens = []
            start = part_tokens[0]['start'] if part_tokens else estimated_start
            end = part_tokens[-1]['end'] if part_tokens else estimated_end
            result.append({**segment, 'id': segment['id'] if index == 0 else None,
                           'start': start, 'end': end, 'japanese': japanese,
                           'vietnamese': translations[index] if exact_translation else (segment['vietnamese'] if index == 0 else ''),
                           'timing': part_tokens, 'flagged': True})
    return result, changed
