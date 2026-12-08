"""Start both local services from one Windows terminal."""

import subprocess
import os
import socket
import sys
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / "backend" / ".venv" / "Scripts" / "python.exe"


def main():
    environment = os.environ.copy()
    environment.setdefault("KOTOBA_WORKER", str(ROOT / "scripts" / "run-ai-worker.cmd"))
    environment.setdefault("KOTOBA_PERSISTENT_WORKER", "1")
    data = Path(environment.get("KOTOBA_DATA", ROOT / "backend" / "data"))
    server = data / "tools" / "llama.cpp" / "llama-server.exe"
    model = data / "models" / "hy-mt3" / "Hy-MT3-1.8B-Q8_0.gguf"
    translation = None
    log = None
    if "KOTOBA_TRANSLATION_URL" not in environment and server.exists() and model.exists():
        with socket.socket() as probe:
            probe.settimeout(.25)
            port_in_use = probe.connect_ex(("127.0.0.1", 8081)) == 0
        if not port_in_use:
            log = (data / "llama-server.log").open("a", encoding="utf-8")
            translation = subprocess.Popen(
                [str(server), "--model", str(model), "--alias", "hy-mt3",
                 "--host", "127.0.0.1", "--port", "8081", "--n-gpu-layers", "99", "--ctx-size", "4096", "--parallel", "2"],
                cwd=server.parent, stdout=log, stderr=subprocess.STDOUT,
            )
            print("Hy-MT3 Q8 server starting on 127.0.0.1:8081", flush=True)
    api = subprocess.Popen(
        [str(PYTHON), "-m", "uvicorn", "app.main:app", "--app-dir", "backend",
         "--host", "127.0.0.1", "--port", "8000"],
        cwd=ROOT, env=environment,
    )
    try:
        for _ in range(60):
            if api.poll() is not None:
                print("Backend failed to start. Read the Python error above.", file=sys.stderr, flush=True)
                return 1
            try:
                with urlopen("http://127.0.0.1:8000/api/health", timeout=0.5):
                    break
            except OSError:
                time.sleep(0.5)
        else:
            print("Backend did not become ready within 30 seconds.", file=sys.stderr, flush=True)
            return 1
        print("Kotoba Studio: http://127.0.0.1:5173", flush=True)
        return subprocess.call(
            ["cmd.exe", "/d", "/c", "npm.cmd", "--prefix", "frontend",
             "run", "dev", "--", "--host", "127.0.0.1", "--port", "5173"],
            cwd=ROOT,
        )
    finally:
        if api.poll() is None:
            api.terminate()
            try:
                api.wait(timeout=5)
            except subprocess.TimeoutExpired:
                api.kill()
        if translation is not None and translation.poll() is None:
            translation.terminate()
            try:
                translation.wait(timeout=5)
            except subprocess.TimeoutExpired:
                translation.kill()
        if log is not None:
            log.close()


if __name__ == "__main__":
    sys.exit(main())
