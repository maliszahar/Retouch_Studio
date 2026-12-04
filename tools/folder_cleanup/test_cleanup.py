"""Safety source/allowlist contracts, NOT execution of Windows cleanup."""
from pathlib import Path
import hashlib
import json
import re
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]
BAT = Path(__file__).with_name('CLEAN_RETOUCH_OLD_FILES_1.0.0.bat')
TEXT = BAT.read_text(encoding='ascii')
HEADER, PS = TEXT.split('#==RS_CLEANUP_PAYLOAD==', 1)


def data(name):
    return json.loads(re.search(r'\$' + name + r" = ConvertFrom-Json @'\n(.*?)\n'@", PS, re.S)[1])


def duplicates():
    return re.findall(r"'([^']+)'", re.search(r'\$Duplicates = @\(([^\n]+)\)', PS)[1])


class CleanupContracts(unittest.TestCase):
    def test_exact_small_allowlist_and_no_directory_or_model_candidates(self):
        candidates = set(data('Legacy')) | {'local_engine/' + n for n in duplicates()} | {'local_engine/Retouch_Studio_1.1.9.ccx'}
        self.assertEqual(len(candidates), 12)
        self.assertEqual(set(data('Legacy')), {
            'manifest.json', 'RS_ENGINE_HIDDEN_START.vbs',
            'local_engine/local_engine/manifest.json',
            'local_engine/local_engine/server.py',
            'local_engine/local_engine/START_LOCAL_ENGINE.bat'})
        self.assertEqual(set(duplicates()), {'PLAN_uk.md','README_uk.md','README_UK.txt',
                         'RETUCH_PIPELINE_DESIGN.md','START_HERE_uk.txt','TEXT_ENCODING_LICENSE.md'})
        protected = {'.zip','.onnx','.pt','.pth','.safetensors','.tflite','.task','.bin','.ckpt','.jpg','.png','.bmp'}
        self.assertFalse(any(Path(n).suffix in protected for n in candidates))
        active = {'local_engine/'+n for n in data('Expected')} | set(data('Wrappers')) | {'local_engine/RS_ENGINE_HIDDEN_START.vbs'}
        self.assertFalse(candidates & active)
        self.assertIn('if ($item.PSIsContainer) { throw', PS)
        self.assertIn('$Relative -notin $Allowed', PS)

    def test_current_release_checksums_are_exact(self):
        self.assertEqual(len(data('Expected')), 36)
        with zipfile.ZipFile(ROOT / 'Retouch_Studio_2.0.21_full.zip') as z:
            for name, digest in data('Expected').items():
                self.assertEqual(hashlib.sha256(z.read('local_engine/'+name)).hexdigest().upper(), digest)
            for name, digest in data('Wrappers').items():
                self.assertEqual(hashlib.sha256(z.read(name)).hexdigest().upper(), digest)

    def test_no_permanent_deletion_no_recursive_walk_or_directory_moves(self):
        for forbidden in ['Remove-Item','Move-Item','Copy-Item','-Recurse', 'Get-ChildItem',
                          '[IO.File]::Delete', '[IO.Directory]::Delete', '[IO.Directory]::Move',
                          'Start-Process','Stop-Process','DeleteValue(', 'SetValue(', 'CreateSubKey(', 'RunAs']:
            self.assertNotIn(forbidden.lower(), TEXT.lower())
        self.assertIsNone(re.search(r'(?im)^\s*@?(del|erase|rmdir|rd|taskkill)\s', TEXT))
        self.assertEqual(PS.count('[IO.File]::Move('),1)
        self.assertIn('[IO.File]::Move($source.FullName, $destination)', PS)
        self.assertNotIn('::Move($source.FullName, $destination,',PS)

    def test_protected_extensions_and_no_whole_folder_cleanup(self):
        line = re.search(r'\$ProtectedExtensions = @\(([^\n]+)\)', PS)[1]
        protected = re.findall(r"'([^']+)'",line)
        for suffix in ['.zip','.pt','.pth','.onnx','.tflite','.task','.safetensors','.ckpt','.bin','.psd','.jpg','.png']:
            self.assertIn(suffix,protected)
        self.assertIn('[IO.Path]::GetExtension($Relative) -in $ProtectedExtensions',PS)
        self.assertIn('$activeName -in @($Expected.PSObject.Properties.Name)',PS)
        self.assertNotIn('Retouch_Lasso/', PS)
        self.assertNotIn('SAM31_Safe_Test/', PS)

    def test_confirmation_and_second_full_check_precede_backup_and_moves(self):
        body=PS[PS.index('    $base = Get-Item'):]
        prompt=body.index("Read-Host 'Type CLEAN")
        confirm=body.index("$answer -cne 'CLEAN'")
        recheck=body.index('    Check-ActiveEngine',prompt)
        current=body.index('    Check-CurrentFiles',prompt)
        mkdir=body.index('[IO.Directory]::CreateDirectory($Backup)')
        move=body.index('[IO.File]::Move(')
        self.assertLess(prompt,confirm);self.assertLess(confirm,recheck)
        self.assertLess(recheck,mkdir);self.assertLess(current,mkdir);self.assertLess(mkdir,move)
        self.assertEqual(body.count('    Check-ActiveEngine'),2)
        self.assertEqual(body.count('    Check-CurrentFiles'),2)
        self.assertLess(body.index('File changed after preview'),move)
        self.assertLess(body.index('Changed during cleanup'),move)

    def test_unknown_old_files_kept_and_duplicates_require_live_twin(self):
        self.assertIn("'KEEP - differs from audited old file: '",PS)
        self.assertIn("$null -ne $twin -and $hash -eq $twin",PS)
        self.assertIn('Root document changed after preview',PS)
        self.assertIn('KEEP - no identical root document',PS)
        self.assertIn('KEEP - old CCX identity was not verified',PS)
        self.assertIn('KEEP - old CCX could not be safely read',PS)

    def test_protocol_health_and_legacy_autostart_guards(self):
        self.assertIn('$command -ine $expectedCommand',PS)
        self.assertIn("$health.service -ne 'retouch-studio-local-engine'",PS)
        self.assertIn("$health.engine_build -ne '2.0.21'",PS)
        self.assertIn('$health.ready -ne $true',PS)
        self.assertIn('$health.engine_dir',PS)
        self.assertIn("'RetouchStudioEngine'",PS)
        self.assertIn('OpenSubKey($Subkey, $false)',PS)
        self.assertEqual(len(re.findall('http://',PS)),1)

    def test_old_ccx_cannot_be_current_installer_or_a_zip_archive(self):
        self.assertIn("$OldCCX = 'local_engine/Retouch_Studio_1.1.9.ccx'",PS)
        self.assertIn("$manifest.version -eq '1.1.9'",PS)
        self.assertIn("$manifest.id -eq 'ua.agentmode.retouchstudio'",PS)
        self.assertIn('[IO.Compression.ZipFile]::OpenRead($file.FullName)',PS)
        self.assertIn('if ($file.Length -gt 2097152)',PS)
        self.assertIn('$entry.Length -gt 65536',PS)
        self.assertIn("'.onnx','.tflite','.task'",PS)

    def test_new_backup_append_journal_and_destination_hash_validation(self):
        self.assertIn("'_RS_CLEANUP_BACKUP_1.0.0_'",PS)
        self.assertIn('[Guid]::NewGuid()',PS)
        self.assertIn('[IO.FileMode]::CreateNew',PS)
        self.assertIn('$Journal.AutoFlush = $true',PS)
        self.assertIn("'PLAN '",PS)
        self.assertIn("'MOVING '",PS)
        self.assertIn("'MOVED_AND_VERIFIED '",PS)
        self.assertIn('Get-FileHash -LiteralPath $destination -Algorithm SHA256',PS)
        self.assertIn('already moved files remain in the backup',PS)

    def test_no_link_traversal_absolute_paths_or_overwriting(self):
        self.assertIn('ReparsePoint',PS)
        self.assertIn('[IO.Path]::IsPathRooted($Relative)',PS)
        self.assertIn("$part -eq '..'",PS)
        self.assertIn('if (Is-Link $item)',PS)
        self.assertIn('if (Is-Link $parent)',PS)
        self.assertIn('if (Test-Path -LiteralPath $Backup)',PS)

    def test_bat_launcher_quoting_and_byte_format(self):
        self.assertIn('DisableDelayedExpansion',HEADER)
        self.assertIn('set "RS_CLEAN_ROOT=%~dp0"',HEADER)
        self.assertIn('-Root $env:RS_CLEAN_ROOT',HEADER)
        self.assertEqual(TEXT.count('#==RS_CLEANUP_PAYLOAD=='),1)
        self.assertIn('exit /b %RC%',HEADER)
        raw=BAT.read_bytes()
        self.assertNotIn(b'\n',raw.replace(b'\r\n',b''))


if __name__=='__main__':
    unittest.main(verbosity=2)
