"""Residual dialogue mixing and cached stems without loading the production model."""
import shutil
import subprocess

import pytest

from app.dialogue import separate, stem_key


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='FFmpeg required')
def test_separation_preserves_non_dialogue_audio(tmp_path):
    import numpy as np
    import soundfile as sf

    rate = 44100
    samples = np.arange(rate, dtype=np.float32) / rate
    music = .2 * np.sin(2 * np.pi * 440 * samples)
    actor = .1 * np.sin(2 * np.pi * 220 * samples)
    original = np.stack([music + actor, .8 * music + actor], axis=1)
    video = tmp_path / 'source.wav'
    sf.write(video, original, rate, subtype='FLOAT')
    project = {'video_path': str(video), 'audio_stream': 0, 'channel': 'mix'}
    calls = []

    def fake_model(audio):
        calls.append(len(audio))
        return .1 * np.sin(2 * np.pi * 220 * np.arange(len(audio)) / rate)

    background, speech = separate(project, tmp_path / 'cache', tmp_path, lambda *args: None,
                                  lambda: False, predict=fake_model)
    assert calls == [rate]
    assert background.name == stem_key(project) + '.background.m4a'
    assert speech.is_file()

    def decoded(path):
        pcm = tmp_path / (path.stem + '.decoded.wav')
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(path), '-ar', str(rate),
                        '-c:a', 'pcm_f32le', str(pcm)], check=True, capture_output=True)
        return sf.read(pcm, dtype='float32', always_2d=True)[0]

    bed, voice = decoded(background)[:rate], decoded(speech)[:rate]
    # AAC introduces a little codec error. Ignore its priming samples.
    assert np.mean(np.abs(bed[4096:-4096, 0] - music[4096:-4096])) < .003
    assert np.mean(np.abs((bed + voice)[4096:-4096] - original[4096:-4096])) < .005
    separate(project, tmp_path / 'cache', tmp_path, lambda *args: None, lambda: False,
             predict=lambda _: pytest.fail('cache should be reused'))


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='FFmpeg required')
@pytest.mark.parametrize('provider,rate', [('dbs-bsrnn',44100),('bandit-v2',48000)])
def test_alternate_providers_keep_stereo_and_separate_caches(tmp_path, provider, rate):
    import numpy as np
    import soundfile as sf
    source = tmp_path/'stereo.wav'
    sf.write(source, np.ones((rate,2),dtype=np.float32)*[.2,.3], rate, subtype='FLOAT')
    project = {'video_path':str(source),'audio_stream':0,'channel':'mix'}
    observed=[]
    def predict(samples):
        observed.append(samples.shape)
        return np.ones_like(samples)*[.05,.07]
    folder=tmp_path/'cache'
    background,speech=separate(project,folder,tmp_path,lambda *_:None,lambda:False,
                               predict=predict,provider=provider)
    assert observed==[(rate,2)]
    assert background.name.startswith(stem_key(project,provider))
    assert background.is_file() and speech.is_file()
    assert background != folder / (stem_key(project)+'.background.m4a')
