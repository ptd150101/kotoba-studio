from app.timing import map_tokens, split_aligned, deduplicate_overlap, plain_with_offsets, timing_quality

def test_realign_reads_only_selected_audio_window(tmp_path):
    import numpy as np
    from app.worker_local import read_wav, write_wav
    path=tmp_path/'clip.wav'
    samples=np.concatenate([np.zeros(16000,dtype='float32'),np.ones(16000,dtype='float32')*.5])
    write_wav(path,samples)
    selection=read_wav(path,1,2)
    assert len(selection)==16000 and selection[0]>.49


def test_align_then_split_keeps_readings_and_absolute_timing():
    source='今日[きょう]は日本語[にほんご]を勉強[べんきょう]します。'
    raw=[{'text':text,'start_time':i*.5,'end_time':(i+1)*.5} for i,text in
         enumerate(('今日','は','日本語','を','勉強','します'))]
    timing=map_tokens(source,raw,10,15)
    cues=split_aligned(source,10,15,timing,max_chars=5)
    assert len(cues)==2
    assert ''.join(c['japanese'] for c in cues)==source
    assert all('[' not in c['japanese'] or c['japanese'].count('[')==c['japanese'].count(']') for c in cues)
    assert cues[0]['end']<=cues[1]['start']
    assert [t['text'] for c in cues for t in c['timing']]==[t['text'] for t in timing]
    assert cues[1]['timing'][0]['char_start']==0


def test_sentence_punctuation_splits_short_aligned_cues():
    source='今日[きょう]です。明日[あした]も行[い]きます。'
    words=[{'text':text,'start_time':i*.4,'end_time':(i+1)*.4} for i,text in
           enumerate(('今日','です','明日','も','行きます'))]
    cues=split_aligned(source,0,3,map_tokens(source,words,0,3))
    assert [cue['japanese'] for cue in cues]==['今日[きょう]です。','明日[あした]も行[い]きます。']
    assert cues[0]['end']<=cues[1]['start']


def test_ass_exports_matching_japanese_and_vietnamese_parts():
    from app.main import make_ass
    source='今日[きょう]です。明日[あした]も行[い]きます。'
    words=[{'text':text,'start_time':i*.4,'end_time':(i+1)*.4} for i,text in
           enumerate(('今日','です','明日','も','行きます'))]
    for timing, status in [(map_tokens(source, words, 0, 3),'aligned'),([], 'unaligned')]:
        ass=make_ass([{'japanese':source,'vietnamese':'Hôm nay. Ngày mai cũng đi.',
                       'start':0,'end':3,'timing':timing,'alignment_status':status}])
        japanese=[line for line in ass.splitlines() if ',Japanese,' in line]
        assert len(japanese)==2
        assert '今日' in japanese[0] and '明日' not in japanese[0]
        assert '明日' in japanese[1] and '今日' not in japanese[1]
        vietnamese=[line for line in ass.splitlines() if ',Vietnamese,' in line]
        assert len(vietnamese)==2
        assert 'Hôm nay.' in vietnamese[0] and 'Ngày mai' not in vietnamese[0]
        assert 'Ngày mai cũng đi.' in vietnamese[1]


def test_translation_parts_preserve_words_and_handle_empty_text():
    from app.timing import translation_parts
    parts=[{'japanese':'いいな。'},{'japanese':'じゃあ多分今日私[わたし]はお寿司[すし]を食[た]べます。'}]
    translated=translation_parts(parts,'Hay đấy. Vậy thì có lẽ hôm nay tôi sẽ ăn sushi.')
    assert translated==['Hay đấy.','Vậy thì có lẽ hôm nay tôi sẽ ăn sushi.']
    assert translation_parts(parts,'')==['','']


def test_repeats_and_unmatched_tokens_are_explicit():
    timing=map_tokens('はい。はい。',[
      {'text':'はい','start_time':0,'end_time':.3},
      {'text':'はい','start_time':.5,'end_time':.8},
      {'text':'未知','start_time':.9,'end_time':1}],0,2)
    assert [t['char_start'] for t in timing[:2]]==[0,3]
    assert timing[2]['status']=='unaligned'
    assert 'flagged' not in split_aligned('はい。はい。',0,2,timing)[0]


def test_dedup_requires_time_overlap_not_just_repeated_text():
    def cue(a,b):
        return {'start':a,'end':b,'japanese':'はい。','timing':[]}
    assert len(deduplicate_overlap([cue(0,1),cue(.1,1.1),cue(2,3)]))==2

def test_overlapping_identical_words_from_two_speakers_are_preserved():
    def cue(speaker):
        return {'start':0,'end':.8,'japanese':'はい。','speaker':speaker,'timing':[]}
    assert len(deduplicate_overlap([cue('Speaker 1'),cue('Speaker 2')]))==2
    assert len(deduplicate_overlap([cue('Speaker 1'),cue('Speaker 1')]))==1


def test_ruby_offsets_keep_complete_annotation():
    assert plain_with_offsets('日本語[にほんご]です')[0]=='日本語です'

def test_leading_unaligned_character_keeps_cue_relative_offset():
    source='「今日[きょう]は日本語[にほんご]を勉強[べんきょう]します。'
    words=[{'text':text,'start_time':i*.5,'end_time':(i+1)*.5} for i,text in
           enumerate(('今日','は','日本語','を','勉強','します'))]
    cues=split_aligned(source,0,5,map_tokens(source,words,0,5),max_chars=5)
    assert cues[0]['japanese'].startswith('「')
    assert cues[0]['timing'][0]['char_start']==1
    assert cues[1]['timing'][0]['char_start']==0

def test_timing_quality_rejects_nonfinite_reversed_and_out_of_bounds_offsets():
    good=map_tokens('今日[きょう]です。',[{'text':'今日','start_time':0,'end_time':.4},
                                  {'text':'です','start_time':.5,'end_time':.8}],0,1)
    assert timing_quality('今日[きょう]です。',0,1,good)=='aligned'
    assert timing_quality('今日[きょう]です。',0,1,[{**good[0],'end':float('nan')}])=='failed'
    assert timing_quality('今日[きょう]です。',0,1,[{**good[0],'char_end':40}])=='failed'
    assert timing_quality('今日[きょう]です。',0,1,list(reversed(good)))=='failed'
    assert timing_quality('今日[きょう]です。',0,1,good[:1])=='partial'

def test_partial_mapping_keeps_other_tokens():
    tokens=map_tokens('今日は学校。',[
        {'text':'今日','start_time':0,'end_time':.3},
        {'text':'未確認','start_time':.3,'end_time':.6},
        {'text':'学校','start_time':.7,'end_time':1.2}],0,2)
    assert tokens[0]['status']=='aligned'
    assert tokens[1]['status']=='unaligned'
    assert tokens[2]['status']=='aligned'
    source='今日[きょう]は日本語[にほんご]を勉強[べんきょう]します。'
    raw=[{'text':text,'start_time':i*.5,'end_time':(i+1)*.5} for i,text in
         enumerate(('今日','未確認','日本語','を','勉強','します'))]
    parts=split_aligned(source,0,5,map_tokens(source,raw,0,5),max_chars=5)
    assert len(parts)==2
    assert ''.join(p['japanese'] for p in parts)==source
    assert sum(t['status']=='unaligned' for p in parts for t in p['timing'])==1
    assert all('flagged' not in p for p in parts)

def test_ass_uses_offsets_and_ruby_timing_when_available():
    from app.main import make_ass
    text='今日[きょう]は晴[は]れ。'
    tokens=map_tokens(text,[{'text':'今日','start_time':0,'end_time':.4},
                            {'text':'は','start_time':.4,'end_time':.6},
                            {'text':'晴','start_time':.6,'end_time':.9},
                            {'text':'れ','start_time':.9,'end_time':1.1}],0,2)
    ass=make_ass([{'start':0,'end':2,'japanese':text,'vietnamese':'Nắng',
                   'timing':tokens,'alignment_status':'aligned'}])
    assert ass.count('\\kf')>=4
    assert 'きょう' in ass and '晴' in ass
    japanese=next(line for line in ass.splitlines() if ',Japanese,' in line)
    ruby=next(line for line in ass.splitlines() if ',Ruby,' in line)
    for line in (japanese,ruby):
        assert r'\1c&H0000D8FF&\2c&H00FFFFFF&' in line
        assert r'\kf' in line


def test_ass_groups_untimed_particle_and_punctuation_with_neighboring_word():
    from app.main import make_ass
    text='「寿司[すし]を食[た]べます。'
    tokens=map_tokens(text,[{'text':'寿司','start_time':.1,'end_time':.5},
                            {'text':'食べます','start_time':.8,'end_time':1.4}],0,2)
    ass=make_ass([{'start':0,'end':2,'japanese':text,'vietnamese':'Ăn sushi.',
                   'timing':tokens,'alignment_status':'partial'}])
    japanese=next(line for line in ass.splitlines() if ',Japanese,' in line)
    assert r'{\kf40}「寿司を' in japanese
    assert r'{\kf60}食べます。' in japanese


def test_ass_unaligned_text_stays_white_without_karaoke_override():
    from app.main import make_ass
    ass=make_ass([{'start':0,'end':2,'japanese':'日本語[にほんご]です。','vietnamese':'Tiếng Nhật.',
                   'timing':[],'alignment_status':'failed'}])
    japanese=next(line for line in ass.splitlines() if ',Japanese,' in line)
    assert r'\1c' not in japanese and r'\kf' not in japanese


def test_renderable_timing_rejects_failed_and_mismatched_text():
    from app.timing import renderable_timing
    tokens = map_tokens('今日', [{'text':'今日','start_time':0,'end_time':.5}],0,1)
    assert timing_quality('今日',0,1,[{**tokens[0],'text':'学校'}]) == 'failed'
    assert renderable_timing('今日',0,1,tokens,'failed') == []
    assert renderable_timing('今日',0,1,tokens,'aligned') == tokens
    assert timing_quality('「今日」',0,1,map_tokens('「今日」',[{'text':'今日','start_time':0,'end_time':.5}],0,1)) == 'aligned'

def test_partial_token_with_wrong_text_is_not_rendered_as_karaoke():
    from app.timing import renderable_timing
    tokens=[{'text':'今日','start':0,'end':.3,'char_start':0,'char_end':2,'status':'aligned'},
            {'text':'学交します','start':.4,'end':.7,'char_start':2,'char_end':7,'status':'partial'}]
    assert timing_quality('今日学校します',0,1,tokens)=='partial'
    assert [t['text'] for t in renderable_timing('今日学校します',0,1,tokens,'partial')]==['今日']


def test_partial_overlap_prefix_trim_requires_matching_time_and_keeps_ruby():
    from app.timing import trim_duplicate_prefix
    previous=map_tokens('今日[きょう]日本語[にほんご]',[
      {'text':'今日','start_time':0,'end_time':.5},{'text':'日本語','start_time':.5,'end_time':1}],0,1)
    source='日本語[にほんご]を勉強[べんきょう]'
    current=map_tokens(source,[{'text':'日本語','start_time':0,'end_time':.5},
        {'text':'を','start_time':.5,'end_time':.6},{'text':'勉強','start_time':.6,'end_time':1}],.5,1.5)
    text,tokens=trim_duplicate_prefix(previous,source,current)
    assert text=='を勉強[べんきょう]' and tokens[0]['char_start']==0
    shifted=[{**t,'start':t['start']+1,'end':t['end']+1} for t in current]
    assert trim_duplicate_prefix(previous,source,shifted)==(source,shifted)


def test_overlap_trim_does_not_delete_uncovered_spoken_text():
    from app.timing import trim_duplicate_prefix
    old=map_tokens('今日学校',[{'text':'今日','start_time':0,'end_time':.4},{'text':'学校','start_time':.5,'end_time':1}],0,1)
    text='今日も学校です'
    new=map_tokens(text,[{'text':'今日','start_time':0,'end_time':.4},{'text':'学校','start_time':.5,'end_time':1},{'text':'です','start_time':1,'end_time':1.5}],0,2)
    assert trim_duplicate_prefix(old,text,new)==(text,new)


def test_invalid_aligner_time_does_not_poison_valid_neighbours():
    tokens=map_tokens('今日学校',[{'text':'今日','start_time':0,'end_time':.4},
        {'text':'未確認','start_time':float('nan'),'end_time':.5},
        {'text':'学校','start_time':.5,'end_time':1}],0,2)
    assert [t['text'] for t in tokens]==['今日','学校']
    assert timing_quality('今日学校',0,2,tokens)=='aligned'
