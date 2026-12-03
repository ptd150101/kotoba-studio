from app.worker_local import split_subtitle, clean_ruby
from app.timing import display_cues, subtitle_pages

def test_long_ruby_line_is_split_without_breaking_readings():
    text='今日[きょう]はいい天気[てんき]ですね。皆[みな]さんと一緒[いっしょ]に日本語[にほんご]を勉強[べんきょう]しましょう。'
    parts=split_subtitle(text,0,12)
    assert ''.join(line for line,_,_ in parts)==text
    assert len(parts)>1
    assert all(line.count('[')==line.count(']') for line,_,_ in parts)
    assert parts[0][1]==0 and parts[-1][2]==12
    assert all(a<b for _,a,b in parts)

def test_unpunctuated_speech_is_bounded():
    text='日本語[にほんご]を勉強[べんきょう]します' * 8
    parts=split_subtitle(text,0,15)
    assert len(parts)>2
    assert all(len(clean_ruby(line))<=36 for line,_,_ in parts)

def test_no_single_character_last_cue():
    text='兄[あに]は大学[だいがく]で英語[えいご]を勉強[べんきょう]していますから英語[えいご]が上手[じょうず]です。' * 2
    parts=split_subtitle(text,0,12)
    assert ''.join(part for part,_,_ in parts)==text
    assert all(7<=len(clean_ruby(part))<=36 for part,_,_ in parts)


def test_short_sentences_and_natural_commas_are_separate_cues():
    for text, first in [('今日[きょう]です。明日[あした]も行[い]きます。','今日[きょう]です。'),
                        ('今日はとてもいい天気ですね、明日も出かけましょう。','今日はとてもいい天気ですね、')]:
        parts=split_subtitle(text,0,4)
        assert parts[0][0]==first
        assert ''.join(part for part,_,_ in parts)==text


def test_ass_pages_match_web_boundaries_and_cover_the_segment():
    source='今日[きょう]です。明日[あした]も行[い]きます。'
    pages=subtitle_pages(source)
    assert [p['japanese'] for p in pages]==['今日[きょう]です。','明日[あした]も行[い]きます。']
    cues=display_cues(source,0,4,[])
    assert [(p['start'],p['end']) for p in cues]==[(0,4*5/13),(4*5/13,4)]
    assert ''.join(p['japanese'] for p in cues)==source
