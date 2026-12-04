"""2.0.16 telemetry contracts: synthetic only, no photo/model/Windows claims."""
import json
from pathlib import Path
import sys
import threading
import time
from unittest.mock import patch

import numpy as np
import pytest

ENGINE = Path(__file__).resolve().parents[1] / 'Retouch_Studio/local_engine'
sys.path.insert(0, str(ENGINE))
import perf_trace as perf
import people_workflow as bridge
import people_worker as worker


def test_timing_allowlist_no_payload_path_or_nonfinite():
    event = perf.clean_event({'stage':'worker.test','ms':1.25,'width':40,'jpeg':'PRIVATE',
                             'mask':'PRIVATE','path':'PRIVATE','error':'PRIVATE','bad':1})
    assert event == {'stage':'worker.test','ms':1.25,'width':40}
    for ms in (-1, float('nan'), float('inf'), '12', True):
        assert perf.clean_event({'stage':'worker.test','ms':ms}) is None
    assert perf.clean_event({'stage':'data:image/png;base64,PRIVATE','ms':1}) is None


def test_failed_span_emits_safe_timing(capsys):
    with pytest.raises(RuntimeError):
        with perf.span('worker.fail', width=10, jpeg='PRIVATE'):
            raise RuntimeError('PRIVATE')
    output = capsys.readouterr().out
    assert 'PRIVATE' not in output
    event = json.loads(output.split('RS_WORKFLOW_TIMING:')[1])
    assert event['failed'] and event['ms'] >= 0 and event['width'] == 10


def test_foreground_records_inference_separately_and_keeps_mask(capsys):
    class Session:
        def get_inputs(self):return [type('Input', (), {'name':'input'})()]
        def run(self,*args):return [np.ones((1,1,1024,1024),np.float32)]
    with patch.object(worker,'session',return_value=Session()):
        result = worker.foreground(np.zeros((16,24,3),np.uint8))
    rows = [json.loads(line.split(':',1)[1]) for line in capsys.readouterr().out.splitlines()
            if line.startswith('RS_WORKFLOW_TIMING:')]
    assert {'worker.preprocess','worker.inference','worker.postprocess','worker.mask_png_overlay_geometry'} <= {r['stage'] for r in rows}
    assert all(r['ms'] >= 0 for r in rows)
    assert (worker.decode(result['mask'],'L') == 255).all()


def test_bridge_receives_real_child_timing_without_payload(tmp_path):
    child = tmp_path/'fake_worker.py'
    child.write_text('import sys,json\np=json.load(sys.stdin)\n'
                     'print("RS_WORKFLOW_TIMING:"+json.dumps({"stage":"worker.fake","ms":1,"jpeg":p["jpeg"]}),flush=True)\n'
                     'print("RS_WORKFLOW_RESULT:"+json.dumps({"mask":"RESULT"}),flush=True)\n')
    rows=[]
    with patch.object(bridge,'discover_python',return_value=Path(sys.executable)), patch.object(bridge,'WORKER',child):
        result=bridge.execute({'op':'foreground','jpeg':'PRIVATE'},timing=rows.append,timeout_seconds=10)
    assert result == {'mask':'RESULT'}
    assert {'worker.fake','bridge.environment_discovery_and_probe','bridge.process_spawn',
            'bridge.payload_json','bridge.stdin_write','bridge.result_json_parse'} <= {r['stage'] for r in rows}
    assert 'PRIVATE' not in json.dumps(rows)


def wait_job(jobs, key):
    until=time.monotonic()+3
    while time.monotonic()<until:
        value=jobs.poll(key)
        if value['state'] not in ('running','cancelling'):return value
        time.sleep(.005)
    raise AssertionError('job hung')


def test_poll_keeps_bounded_timing_on_failure():
    def runner(payload,progress=None,timing=None):
        for _ in range(300):timing({'stage':'worker.partial','ms':1,'jpeg':'PRIVATE'})
        raise RuntimeError('expected synthetic failure')
    jobs=bridge.Jobs(runner=runner)
    key=jobs.start({'op':'foreground','jpeg':'PRIVATE'})['job_id']
    result=wait_job(jobs,key)
    assert result['state']=='error' and len(result['timings'])==256
    assert 'PRIVATE' not in json.dumps(result['timings'])


def test_poll_exposes_partial_timing_while_worker_runs():
    entered=threading.Event();finish=threading.Event()
    def runner(payload,progress=None,timing=None):
        timing({'stage':'worker.live','ms':2});entered.set();finish.wait(2)
        return {'empty':True}
    jobs=bridge.Jobs(runner=runner)
    key=jobs.start({'op':'foreground','jpeg':'PRIVATE'})['job_id']
    assert entered.wait(2)
    try:
        partial=jobs.poll(key)
        assert partial['state']=='running' and partial['timings'][0]['stage']=='worker.live'
    finally:finish.set()
    result=wait_job(jobs,key)
    assert result['state']=='done'
    assert result['timings'][-1]['stage']=='bridge.job_total'


def test_http_headers_include_numeric_server_phases():
    import importlib.util
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    spec=importlib.util.spec_from_file_location('rs_perf_server',ENGINE/'server.py')
    server=importlib.util.module_from_spec(spec);spec.loader.exec_module(server)
    httpd=ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
    thread=threading.Thread(target=httpd.serve_forever,daemon=True);thread.start()
    conn=HTTPConnection('127.0.0.1',httpd.server_port,timeout=5)
    try:
        for _ in range(2):
            conn.request('POST','/workflow/photo_status',body=json.dumps({'photo_id':'synthetic'}),
                         headers={'Host':'127.0.0.1:8765','Content-Type':'text/plain'})
            response=conn.getresponse()
            assert response.status==200
            assert json.loads(response.read())['ok']
            for name in ('body_read','request_json','response_json'):
                assert float(response.getheader('X-RS-'+name))>=0
    finally:
        conn.close();httpd.shutdown();httpd.server_close();thread.join(2)
