"""1.0.0 public model downloader. Network allowed here only, never during tests.

First download resolves upstream main to an immutable commit and records every
Hub file digest. Reruns keep that revision. No login/token or remote Python code.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import time
import urllib.parse
import urllib.request
import uuid

from core import MODEL_ROOT, MODELS, VERSION, owned_directory, safe_path, verify_bundle, write_new_json


def remote_plan(key):
    from huggingface_hub import HfApi
    spec = MODELS[key]
    api = HfApi(token=False)
    info = api.model_info(spec['repo'], revision='main', files_metadata=True, token=False)
    revision = info.sha
    if len(revision) != 40 or any(c not in '0123456789abcdef' for c in revision):
        raise ValueError('Hub did not return an immutable revision')
    selected = {}
    for file in info.siblings:
        name = file.rfilename
        safe_path(Path.cwd(), name)
        license_file = any(word in name.lower() for word in ['license', 'licence', 'notice'])
        if key == 'pyrafuse_base':
            include = name.startswith('base/') and name.endswith(('.json', '.pt', '.safetensors'))
        else:
            include = name in ['model.safetensors', 'config.json', 'preprocessor_config.json', 'processor_config.json']
        if not include and not (license_file and (name.endswith(('.md', '.txt')) or not Path(name).suffix) or name == 'README.md'):
            continue
        lfs = file.lfs
        digest = (lfs.get('sha256') if isinstance(lfs, dict) else getattr(lfs, 'sha256', None)) if lfs else file.blob_id
        algorithm = 'sha256' if lfs else 'git_sha1'
        size = file.size
        if not isinstance(size, int) or size < 0 or not isinstance(digest, str):
            raise ValueError('Hub omitted file size/digest: ' + name)
        if len(digest) != (64 if lfs else 40) or any(c not in '0123456789abcdef' for c in digest):
            raise ValueError('Invalid Hub digest')
        selected[name] = {'size': size, 'upstream_algorithm': algorithm, 'upstream_digest': digest}
    if not all(name in selected for name in spec['required']):
        raise ValueError('Published checkpoint layout differs from the tested contract: ' + key)
    return {'version': VERSION, 'repo': spec['repo'], 'revision': revision, 'files': selected}


def verify_remote(path, expected):
    if path.stat().st_size != expected['size']: raise ValueError('Existing file has wrong size: ' + path.name)
    sha = hashlib.sha256()
    git = hashlib.sha1(('blob ' + str(expected['size']) + '\0').encode('ascii'))
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            sha.update(block); git.update(block)
    actual = sha.hexdigest() if expected['upstream_algorithm'] == 'sha256' else git.hexdigest()
    if actual != expected['upstream_digest']: raise ValueError('File digest mismatch: ' + path.name)
    return {'size': expected['size'], 'sha256': sha.hexdigest()}


def download_file(folder, plan, name, expected, opener=urllib.request.urlopen):
    target = safe_path(folder, name)
    if target.exists():
        receipt = verify_remote(target, expected)
        print('VALID, SKIP: ' + name, flush=True)
        return receipt
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + '.' + uuid.uuid4().hex + '.part')
    url = 'https://huggingface.co/' + plan['repo'] + '/resolve/' + plan['revision'] + '/' + urllib.parse.quote(name, safe='/')
    received, last = 0, time.monotonic()
    request = urllib.request.Request(url, headers={'User-Agent': 'Retouch-Skin-Compare/1.0.0'})
    with opener(request, timeout=90) as response, part.open('xb') as output:
        while True:
            block = response.read(1024 * 1024)
            if not block: break
            received += len(block)
            if received > expected['size']: raise ValueError('Download exceeds expected size')
            output.write(block)
            if time.monotonic()-last > 5:
                print('  ' + name + ': ' + str(received//1048576) + '/' + str(expected['size']//1048576) + ' MiB', flush=True)
                last = time.monotonic()
    receipt = verify_remote(part, expected)
    # Windows rename refuses to replace an existing destination. Linux tests use
    # an atomic hard link for the same no-overwrite property.
    if os.name == 'nt': part.rename(target)
    else:
        os.link(part, target)
        part.unlink()  # only our verified staging file, never an existing model
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-root', type=Path, default=MODEL_ROOT)
    args = parser.parse_args()
    os.environ['HF_HUB_DISABLE_IMPLICIT_TOKEN'] = '1'
    os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
    print('Retouch Skin Compare 1.0.0: THREE experimental models, sequential local testing.')
    print('Several GB of weights. Allow about 30 GB free disk for models, environment and temporary files.')
    print('Models: ' + str(args.model_root))
    print('No plugin/SAM changes. No photos uploaded. No credentials requested.')
    print('READ TERMS before downloading:')
    print('https://github.com/jamal-saeedi/PyraFuse/blob/69846d706215f14129963ab3cf9a41f377ad9aa9/NOTICE')
    print('https://github.com/facebookresearch/dinov3/blob/main/LICENSE.md')
    print('https://github.com/facebookresearch/sapiens2/blob/7e5bae88456ac418ff0e58e74106c9fe192055d4/LICENSE.md')
    print('Sapiens2 has restrictions including biometric processing. This tool is NOT legal clearance.')
    if input('If you have reviewed applicable terms and wish to download for evaluation, type YES: ').strip() != 'YES':
        raise RuntimeError('Cancelled before model folder creation')
    root = owned_directory(args.model_root)
    failures = []
    for key, spec in MODELS.items():
        print('\nMODEL: ' + spec['name'], flush=True)
        try:
            folder = safe_path(root, key)
            if (folder / 'verified.json').is_file():
                verify_bundle(root, key)
                print('Complete bundle reverified, SKIP.'); continue
            folder = owned_directory(folder)
            plan_file = folder / 'download_plan.json'
            if plan_file.exists():
                plan = json.loads(plan_file.read_text(encoding='utf-8'))
                if plan['version'] != VERSION or plan['repo'] != spec['repo'] or len(plan['revision']) != 40 or any(c not in '0123456789abcdef' for c in plan['revision']):
                    raise ValueError('Wrong existing download plan')
                if not all(name in plan['files'] for name in spec['required']): raise ValueError('Incomplete download plan')
            else:
                plan = remote_plan(key)
                write_new_json(plan_file, plan)
            print('Pinned revision: ' + plan['revision'], flush=True)
            files = {name: download_file(folder, plan, name, expected) for name, expected in plan['files'].items()}
            write_new_json(folder / 'verified.json', {**plan, 'files': files})
            verify_bundle(root, key)
            print('VERIFIED: ' + spec['name'], flush=True)
        except Exception as error:
            # Do not print signed redirect URLs, tokens, environment or photo paths.
            print('FAILED: ' + key + ': ' + type(error).__name__, flush=True)
            if isinstance(error, (ValueError, RuntimeError)): print(str(error), flush=True)
            print('No existing model deleted/overwritten. Partial .part files are left in this test folder.')
            print('401/403: check model access/terms in your browser; do not send any token in chat.')
            failures.append(key)
    if failures: raise SystemExit('Some bundles unavailable: ' + ', '.join(failures) + '. Valid bundles remain usable.')
    print('\nAll three verified. Next: 3_START_TEST.bat')


if __name__ == '__main__': main()
