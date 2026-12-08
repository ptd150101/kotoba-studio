import json
import os
import sys
import textwrap

import pytest

from app import main


def test_persistent_worker_reuses_process_and_survives_request_failure(tmp_path, monkeypatch):
    script=tmp_path/'worker.py'
    script.write_text(textwrap.dedent('''\
        import json, os, sys
        print('KOTOBA_READY', file=sys.stderr, flush=True)
        for line in sys.stdin:
            request=json.loads(line)
            if request['fail']:
                result={'ok':False,'error':'request failed'}
            else:
                result={'ok':True,'result':{'pid':os.getpid(),'value':request['value']}}
            print(json.dumps(result),flush=True)
    '''),encoding='utf-8')
    if os.name == 'nt':
        worker=tmp_path/'worker.cmd'
        worker.write_text(f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n',encoding='utf-8')
    else:
        worker=tmp_path/'worker.sh'
        worker.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n',encoding='utf-8')
        worker.chmod(0o755)
    monkeypatch.setenv('KOTOBA_PERSISTENT_WORKER','1')
    try:
        first=json.loads(main.run_worker_step('job-one',str(worker),{'fail':False,'value':1},os.environ.copy()))
        with pytest.raises(RuntimeError,match='request failed'):
            main.run_worker_step('job-fail',str(worker),{'fail':True},os.environ.copy())
        second=json.loads(main.run_worker_step('job-two',str(worker),{'fail':False,'value':2},os.environ.copy()))
        assert first['pid']==second['pid']
        assert second['value']==2
        assert not main.RUNNING
    finally:
        main._stop_persistent_worker()
        main.PERSISTENT_PROCESS=None
