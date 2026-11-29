"""Regression checks for downloaded checkpoints and incompatible runtimes."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from types import SimpleNamespace
import sys
import unittest

from app import providers, hf_credentials


class ProviderDownloadTests(unittest.TestCase):
    def test_credential_store_reads_saved_token(self):
        with patch.object(hf_credentials.keyring, 'set_password') as save, patch.object(hf_credentials.keyring, 'get_password', return_value='hf_saved'):
            hf_credentials.save_token('hf_saved')
            save.assert_called_once_with('kotoba-studio', 'huggingface-token', 'hf_saved')
            self.assertEqual(hf_credentials.get_token(), 'hf_saved')

    def test_model_progress_tracks_actual_downloaded_bytes(self):
        class FakeTqdm:
            def __init__(self, total=0, **kwargs):
                self.n = 0
            def update(self, amount=1):
                self.n += amount
                return None

        observed = []
        def download(*, filename, tqdm_class, **kwargs):
            progress = tqdm_class(total=100)
            progress.update(25)
            observed.append(job['progress'])
            progress.update(75)
            observed.append(job['progress'])

        fake_hub = SimpleNamespace(
            HfApi=lambda: SimpleNamespace(model_info=lambda *a, **kw: SimpleNamespace(
                siblings=[SimpleNamespace(rfilename='VAD/model.pth.tar', size=100)])),
            hf_hub_download=download,
        )
        fake_tqdm = SimpleNamespace(tqdm=FakeTqdm)
        job = {'progress': None, 'completed_bytes': 0, 'total_bytes': 0}
        with TemporaryDirectory() as folder, patch.dict(sys.modules, {
            'huggingface_hub': fake_hub, 'tqdm': SimpleNamespace(auto=fake_tqdm),
            'tqdm.auto': fake_tqdm,
        }), patch.object(providers, 'get_token', return_value=None):
            providers._download_model(Path(folder), 'firered', job)
        self.assertEqual(observed, [25, 99])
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

    def test_pyannote_requires_token_before_download(self):
        with TemporaryDirectory() as folder, patch.object(providers, '_has_module', return_value=True), patch.dict('os.environ', {'HF_TOKEN': ''}):
            result = providers.status(Path(folder), 'pyannote')
            self.assertEqual(result['state'], 'access')
            self.assertFalse(result['can_install'])

    def test_nemotron_can_download_but_is_not_reported_ready(self):
        with TemporaryDirectory() as folder, patch.object(providers, "_has_module", return_value=True), patch.object(providers, "version", return_value="4.57.6"):
            root = Path(folder)
            self.assertEqual(providers.status(root, "nemotron")["state"], "model")
            self.assertTrue(providers.status(root, "nemotron")["can_install"])
            checkpoint = providers.model_path(root, "nemotron") / "model.safetensors"
            checkpoint.parent.mkdir(parents=True)
            checkpoint.write_bytes(b"checkpoint")
            result = providers.status(root, "nemotron")
            self.assertEqual(result["state"], "incompatible")
            self.assertFalse(result["installed"])


if __name__ == "__main__":
    unittest.main()
