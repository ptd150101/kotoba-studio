"""Regression checks for downloaded checkpoints and incompatible runtimes."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from types import SimpleNamespace
import sys
import time
import unittest

from app import providers, hf_credentials
from app import worker_local


class ProviderDownloadTests(unittest.TestCase):
    def test_credential_store_reads_saved_token(self):
        with patch.object(hf_credentials.keyring, 'set_password') as save, patch.object(hf_credentials.keyring, 'get_password', return_value='hf_saved'):
            hf_credentials.save_token('hf_saved')
            save.assert_called_once_with('kotoba-studio', 'huggingface-token', 'hf_saved')
            self.assertEqual(hf_credentials.get_token(), 'hf_saved')

    def test_model_progress_tracks_actual_downloaded_bytes(self):
        def download(*, filename, local_dir, **kwargs):
            self.assertNotIn('tqdm_class', kwargs)
            incomplete = Path(local_dir) / '.cache/huggingface/download/VAD/weight.incomplete'
            incomplete.parent.mkdir(parents=True, exist_ok=True)
            incomplete.write_bytes(b'x' * 25)
            time.sleep(.7)
            self.assertEqual(job['progress'], 25)
            incomplete.write_bytes(b'x' * 75)
            time.sleep(.7)
            self.assertEqual(job['progress'], 75)
        fake_hub = SimpleNamespace(
            HfApi=lambda: SimpleNamespace(model_info=lambda *a, **kw: SimpleNamespace(
                siblings=[SimpleNamespace(rfilename='VAD/model.pth.tar', size=100)])),
            hf_hub_download=download,
        )
        job = {'progress': None, 'completed_bytes': 0, 'total_bytes': 0}
        with TemporaryDirectory() as folder, patch.dict(sys.modules, {
            'huggingface_hub': fake_hub,
        }), patch.object(providers, 'get_token', return_value=None):
            providers._download_model(Path(folder), 'firered', job)
        self.assertEqual(job['completed_bytes'], 100)
        self.assertEqual(job['total_bytes'], 100)

    def test_firered_checkpoint_is_recognized(self):
        with TemporaryDirectory() as folder, patch.object(providers, "_has_module", return_value=True):
            root = Path(folder)
            checkpoint = providers.model_path(root, "firered") / "VAD" / "model.pth.tar"
            checkpoint.parent.mkdir(parents=True)
            checkpoint.write_bytes(b"checkpoint")
            result = providers.status(root, "firered")
            self.assertEqual(result["state"], "ready")
            self.assertTrue(result["model_downloaded"])

    def test_vieneu_package_alone_is_not_ready(self):
        with TemporaryDirectory() as folder, patch.object(providers, '_has_module', return_value=True), \
             patch.object(providers, 'vieneu_model_ready', return_value=False):
            result = providers.status(Path(folder), 'vieneu')
            self.assertEqual(result['state'], 'model')
            self.assertTrue(result['can_install'])

    def test_vieneu_install_downloads_then_verifies_offline(self):
        with TemporaryDirectory() as folder, patch.object(providers, '_has_module', return_value=True), \
             patch.object(providers, 'vieneu_model_ready', side_effect=[False, True, True]), \
             patch.object(providers, '_download_vieneu') as download, \
             patch.object(providers.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run:
            job = {'state': 'running', 'step': 'preparing', 'progress': None, 'error': ''}
            providers._install(Path(folder), 'vieneu', job)
            download.assert_called_once_with(job)
            self.assertEqual(run.call_args.kwargs['env']['HF_HUB_OFFLINE'], '1')
            self.assertEqual(job['state'], 'done')

    def test_vieneu_download_includes_backbone_and_codec(self):
        sizes = {repo: {name: 10 for name in names} for repo, names in providers.VIENEU_FILES.items()}
        fake_hub = SimpleNamespace(
            HfApi=lambda: SimpleNamespace(model_info=lambda repo, **kw: SimpleNamespace(
                siblings=[SimpleNamespace(rfilename=name, size=size) for name, size in sizes[repo].items()])),
            hf_hub_download=lambda **kw: downloaded.append((kw['repo_id'], kw['filename'])),
            try_to_load_from_cache=lambda *a: None,
        )
        downloaded = []
        job = {'progress': None, 'total_bytes': 0, 'completed_bytes': 0}
        with TemporaryDirectory() as folder, patch.dict(sys.modules, {
            'huggingface_hub': fake_hub,
            'huggingface_hub.constants': SimpleNamespace(HF_HUB_CACHE=folder),
        }):
            providers._download_vieneu(job)
        self.assertEqual(set(downloaded), {(repo, name) for repo, names in providers.VIENEU_FILES.items() for name in names})
        self.assertEqual(job['progress'], 99)
        self.assertEqual(job['completed_bytes'], job['total_bytes'])

    def test_vieneu_install_rejects_model_that_cannot_load_offline(self):
        with TemporaryDirectory() as folder, patch.object(providers, '_has_module', return_value=True), \
             patch.object(providers, 'vieneu_model_ready', return_value=True), \
             patch.object(providers.subprocess, 'run', return_value=SimpleNamespace(returncode=1, stderr='missing codec')):
            job = {'state': 'running', 'step': 'preparing', 'progress': None, 'error': ''}
            providers._install(Path(folder), 'vieneu', job)
            self.assertEqual(job['state'], 'failed')
            self.assertIn('missing codec', job['error'])
            self.assertFalse((providers.model_path(Path(folder), 'vieneu') / '.ready').exists())

    def test_pyannote_requires_token_before_download(self):
        with TemporaryDirectory() as folder, patch.object(providers, '_has_module', return_value=True), patch.dict('os.environ', {'HF_TOKEN': ''}):
            result = providers.status(Path(folder), 'pyannote')
            self.assertEqual(result['state'], 'access')
            self.assertFalse(result['can_install'])

    def test_nemotron_can_download_but_is_not_reported_ready(self):
        with TemporaryDirectory() as folder, patch.object(providers, "_has_module", return_value=True):
            root = Path(folder)
            self.assertEqual(providers.status(root, "nemotron")["state"], "model")
            self.assertTrue(providers.status(root, "nemotron")["can_install"])
            checkpoint = providers.model_path(root, "nemotron") / "model.safetensors"
            checkpoint.parent.mkdir(parents=True)
            checkpoint.write_bytes(b"checkpoint")
            result = providers.status(root, "nemotron")
            self.assertEqual(result["state"], "runtime")
            self.assertFalse(result["installed"])
            self.assertTrue(result["can_install"])
            runtime = providers.nemotron_runtime(root) / '.kotoba-ready'
            runtime.parent.mkdir(parents=True)
            runtime.write_text('# isolated Transformers 5')
            self.assertEqual(providers.status(root, 'nemotron')['state'], 'ready')

    def test_nemotron_uses_separate_transformers_runtime(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            checkpoint = root / 'models/nemotron/model.safetensors'
            checkpoint.parent.mkdir(parents=True)
            checkpoint.write_bytes(b'weights')
            runtime = providers.nemotron_runtime(root)
            runtime.mkdir(parents=True)
            (runtime / '.kotoba-ready').write_text('ready')
            fake_result = SimpleNamespace(returncode=0, stdout='[[0.1,1.2,"0"]]', stderr='')
            with patch.object(worker_local, 'MODEL_ROOT', root / 'models'), \
                 patch.dict(sys.modules, {'torch': SimpleNamespace()}), \
                 patch.object(worker_local.subprocess, 'run', return_value=fake_result) as call:
                turns, limit = worker_local.diarize(root / 'audio.wav', 'nemotron', None)
            self.assertEqual(turns, [(0.1, 1.2, '0')])
            self.assertFalse(limit)
            self.assertTrue(call.call_args.kwargs['env']['PYTHONPATH'].startswith(str(runtime)))

    def test_nemotron_install_reuses_downloaded_weights(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            checkpoint = providers.model_path(root, 'nemotron') / 'model.safetensors'
            checkpoint.parent.mkdir(parents=True)
            checkpoint.write_bytes(b'weights')
            job = {'id': 'test', 'provider': 'nemotron', 'state': 'running',
                   'step': 'preparing', 'progress': None, 'error': ''}
            with patch.object(providers.shutil, 'which', return_value='uv'), \
                 patch.object(providers, '_has_module', return_value=True), \
                 patch.object(providers.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run, \
                 patch.object(providers, '_download_model') as download:
                providers._install(root, 'nemotron', job)
            self.assertEqual(job['state'], 'done')
            self.assertEqual(job['progress'], 100)
            self.assertTrue(providers.nemotron_runtime_ready(root))
            self.assertIn('--target', run.call_args.args[0])
            download.assert_not_called()


if __name__ == "__main__":
    unittest.main()
