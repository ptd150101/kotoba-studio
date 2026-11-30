import ctypes
import os
import tempfile
import time
from pathlib import Path

os.environ['KOTOBA_DATA'] = tempfile.mkdtemp(prefix='kotoba-windows-delete-')
from fastapi.testclient import TestClient
from app import main

client = TestClient(main.app)


def test_delete_returns_while_video_file_is_locked():
    pid = 'a13f79b8-32ba-4a55-b9a2-b38d06624242'
    video = main.ROOT / f'{pid}.mp4'
    video.write_bytes(b'fake video for deletion test')
    with main.database() as db:
        db.execute('INSERT INTO projects(id,name,video_path) VALUES(?,?,?)',
                   (pid, 'Windows locked video', str(video)))

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                                   ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                                   ctypes.c_void_p]
    kernel.CreateFileW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.CreateFileW(str(video), 0x80000000, 0, None, 3, 0x80, None)
    assert handle not in (None, ctypes.c_void_p(-1).value)
    try:
        started = time.monotonic()
        result = client.delete(f'/api/projects/{pid}')
        assert result.status_code == 202, result.text
        assert time.monotonic() - started < 2
        assert client.get(f'/api/projects/{pid}').status_code == 404
        assert video.exists()
        assert client.get(f'/api/deletions/{pid}').json()['state'] == 'pending'
    finally:
        kernel.CloseHandle(handle)
    for _ in range(100):
        if client.get(f'/api/deletions/{pid}').json()['state'] == 'done':
            break
        time.sleep(.1)
    assert client.get(f'/api/deletions/{pid}').json()['state'] == 'done'
    assert not video.exists()
