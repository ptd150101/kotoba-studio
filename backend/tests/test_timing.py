from app.timing import map_tokens, split_aligned, deduplicate_overlap, plain_with_offsets, timing_quality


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


def test_repeats_and_unmatched_tokens_are_explicit():
    timing=map_tokens('はい。はい。',[
      {'text':'はい','start_time':0,'end_time':.3},
      {'text':'はい','start_time':.5,'end_time':.8},
      {'text':'未知','start_time':.9,'end_time':1}],0,2)
    assert [t['char_start'] for t in timing[:2]]==[0,3]
    assert timing[2]['status']=='unaligned'
    assert split_aligned('はい。はい。',0,2,timing)[0]['flagged']


def test_dedup_requires_time_overlap_not_just_repeated_text():
    def cue(a,b):
        return {'start':a,'end':b,'japanese':'はい。','timing':[]}
    assert len(deduplicate_overlap([cue(0,1),cue(.1,1.1),cue(2,3)]))==2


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

def test_quality_checks_token_text_and_japanese_brackets():
    from app.timing import normalized
    assert normalized('「今日」（学校）')=='今日学校'
    timing=[{'text':'学校','start':0,'end':.3,'char_start':0,'char_end':2,'status':'aligned'}]
    assert timing_quality('今日。',0,1,timing)=='failed'

def test_failed_alignment_is_static_in_ass():
    from app.main import make_ass
    cue={'start':0,'end':1,'japanese':'今日[きょう]。','vietnamese':'Hôm nay',
         'timing':[{'text':'今日','start':0,'end':.3,'char_start':0,'char_end':2,'status':'aligned'}],
         'alignment_status':'failed'}
    assert '\\k' not in make_ass([cue])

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
    assert all(p['flagged'] for p in parts)

def test_ass_uses_offsets_and_ruby_timing_when_available():
    from app.main import make_ass
    text='今日[きょう]は晴[は]れ。'
    tokens=map_tokens(text,[{'text':'今日','start_time':0,'end_time':.4},
                            {'text':'は','start_time':.4,'end_time':.6},
                            {'text':'晴','start_time':.6,'end_time':.9},
                            {'text':'れ','start_time':.9,'end_time':1.1}],0,2)
    ass=make_ass([{'start':0,'end':2,'japanese':text,'vietnamese':'Nắng',
                   'timing':tokens,'alignment_status':'aligned'}])
    assert ass.count('\\k')>=4
    assert 'きょう' in ass and '晴' in ass
