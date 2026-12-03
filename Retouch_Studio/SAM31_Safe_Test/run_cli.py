"""SAM31 Safe Test 1.0.0 - optional local CLI / diagnostics; no network calls."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

from safe_core import DEFAULT_CHECKPOINT, ROOT, new_run, sha256, validate_prompts, write_json


def main():
    parser=argparse.ArgumentParser(description='Local SAM 3.1 Multiplex test; results are always a NEW folder.')
    parser.add_argument('--mode',choices=['diagnose','auto','refine'],default='auto')
    parser.add_argument('--checkpoint',default=DEFAULT_CHECKPOINT)
    parser.add_argument('--photo',type=Path)
    parser.add_argument('--prompts',type=Path,help='JSON: 1/2 -> normalized [x,y,label] points; optional roi')
    parser.add_argument('--max-side',type=int,choices=[1600,2048,3072],default=2048)
    parser.add_argument('--results-root',type=Path,default=ROOT/'results')
    args=parser.parse_args()
    if args.mode!='diagnose' and not args.photo: parser.error('--photo is required for inference')
    prompts=None
    if args.mode=='refine':
        if not args.prompts: parser.error('--prompts is required for refine')
        prompts=validate_prompts(json.loads(args.prompts.read_text(encoding='utf-8')))
    out=new_run(args.results_root)
    write_json(out/'job.json',{'mode':args.mode,'checkpoint':args.checkpoint,
                             'photo':str(args.photo.resolve()) if args.photo else None,
                             'photo_sha256':sha256(args.photo) if args.photo else None,
                             'max_side':args.max_side,'prompts':prompts,'roi':(prompts or {}).get('roi')})
    print('Result folder:',out,flush=True)
    print('Phase/error log: run.log. Model is local; inference network access is disabled.',flush=True)
    with (out/'run.log').open('wb') as log:
        worker=subprocess.Popen([sys.executable,'-u',str(ROOT/'backend.py'),'--job',str(out/'job.json')],
                                cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        began=time.monotonic()
        try:
            while True:
                try:
                    code=worker.wait(timeout=.5)
                    break
                except subprocess.TimeoutExpired:
                    limit=300 if args.mode=='diagnose' else 900
                    if time.monotonic()-began > limit or (out/'run.log').stat().st_size > 16*1024*1024:
                        raise TimeoutError('Time/log ceiling exceeded')
        except (TimeoutError,KeyboardInterrupt) as error:
            worker.terminate()
            try:worker.wait(timeout=3)
            except subprocess.TimeoutExpired:worker.kill();worker.wait(timeout=3)
            print('Cancelled/timeout:',type(error).__name__)
            code=2
    write_json(out/'launcher_status.json',{'returncode':code})
    print('Completed. Inspect report.json, run.log and masks/ in:',out)
    return code


if __name__=='__main__':sys.exit(main())
