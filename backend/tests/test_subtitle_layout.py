from app.worker_local import split_subtitle, clean_ruby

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
    assert all(len(clean_ruby(line))<=30 for line,_,_ in parts)
