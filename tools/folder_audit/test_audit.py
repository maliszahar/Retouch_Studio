"""Source/manifest contracts for the standalone read-only Windows audit BAT."""
import hashlib
import json
from pathlib import Path
import re
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]
BAT = Path(__file__).with_name('CHECK_RETOUCH_FOLDERS_1.0.0.bat')
TEXT = BAT.read_text(encoding='ascii')
HEADER, PAYLOAD = TEXT.split('#==RS_POWERSHELL_PAYLOAD==', 1)


def embedded(name):
    return json.loads(re.search(r'\$' + name + r" = ConvertFrom-Json @'\n(.*?)\n'@", PAYLOAD, re.S)[1])


class AuditContracts(unittest.TestCase):
    def test_bat_is_ascii_crlf_and_uses_environment_for_paths(self):
        raw = BAT.read_bytes()
        self.assertNotIn(b'\n', raw.replace(b'\r\n', b''))
        self.assertIn('DisableDelayedExpansion', HEADER)
        self.assertIn('set "RS_AUDIT_SELF=%~f0"', HEADER)
        self.assertIn('set "RS_AUDIT_ROOT=%~dp0"', HEADER)
        self.assertIn('-Root $env:RS_AUDIT_ROOT', HEADER)
        self.assertIn('$env:RS_AUDIT_SELF', HEADER)
        self.assertIn('exit /b %RC%', HEADER)
        self.assertIn("$marker='#==RS_'+'POWERSHELL_PAYLOAD=='", HEADER)
        self.assertEqual(TEXT.count('#==RS_POWERSHELL_PAYLOAD=='), 1)

    def test_embedded_engine_manifest_matches_exact_release_archive_and_source(self):
        expected = embedded('Expected')
        with zipfile.ZipFile(ROOT / 'Retouch_Studio_2.0.21_full.zip') as archive:
            actual_names = {n.removeprefix('local_engine/') for n in archive.namelist() if n.startswith('local_engine/')}
            self.assertEqual(set(expected), actual_names)
            for name, digest in expected.items():
                with self.subTest(name=name):
                    source = (ROOT / 'Retouch_Studio/local_engine' / name).read_bytes()
                    self.assertEqual(digest, hashlib.sha256(source).hexdigest().upper())
                    self.assertEqual(archive.read('local_engine/' + name), source)
        self.assertIn('engine_start.ps1', expected)
        self.assertIn('sam31_contact.py', expected)
        self.assertIn('mask_composition.py', expected)

    def test_root_wrappers_match_release_and_source(self):
        with zipfile.ZipFile(ROOT / 'Retouch_Studio_2.0.21_full.zip') as archive:
            for name, digest in embedded('Wrappers').items():
                source = (ROOT / 'Retouch_Studio' / name).read_bytes()
                self.assertEqual(hashlib.sha256(source).hexdigest().upper(), digest)
                self.assertEqual(archive.read(name), source)

    def test_no_delete_move_registry_mutation_or_process_commands(self):
        for command in ['Remove-Item', 'Move-Item', 'Copy-Item', 'Rename-Item',
                        'Set-Item', 'Set-Content', 'Add-Content', 'Out-File',
                        'Start-Process', 'Stop-Process', 'Invoke-Expression',
                        'SetValue(', 'DeleteValue(', 'CreateSubKey(', 'reg.exe',
                        'schtasks', 'RunAs', 'taskkill']:
            with self.subTest(command=command):
                self.assertNotIn(command.lower(), TEXT.lower())
        self.assertIsNone(re.search(r'(?im)^\s*@?(?:del|erase|rmdir|rd)\s', TEXT))
        self.assertIn('OpenSubKey($Subkey, $false)', PAYLOAD)
        self.assertIn("'RetouchStudioEngine'", PAYLOAD)

    def test_archives_and_user_payloads_not_in_hash_allowlist(self):
        for name in embedded('Expected'):
            self.assertNotIn(Path(name).suffix, ['.zip', '.pt', '.pth', '.onnx', '.tflite', '.task'])
            self.assertNotIn(Path(name).name, ['settings.json', 'sam31_config.json', 'engine_log.txt', 'engine_launcher.log'])
        self.assertIn("if ($entry.Extension -ieq '.zip') { continue }", PAYLOAD)
        self.assertIn("if ($item.Extension -ieq '.zip') { throw 'ZIP read is forbidden.' }", PAYLOAD)
        self.assertNotIn('-Recurse', PAYLOAD)
        self.assertNotIn('ZipFile', PAYLOAD)
        self.assertNotIn('.jpg', PAYLOAD)
        self.assertIn('$item.Length -gt 2097152', PAYLOAD)

    def test_two_independent_passes_and_changing_source_not_declared_safe(self):
        self.assertIn("$First[$name] = Hash-SmallSource ('local_engine\\' + $name)", PAYLOAD)
        self.assertIn("$Second[$name] = Hash-SmallSource ('local_engine\\' + $name)", PAYLOAD)
        self.assertIn("if ($First[$name] -ne $Second[$name]) { $status = 'CHANGED_DURING_AUDIT' }", PAYLOAD)
        self.assertIn("$a = Hash-SmallSource $property.Name", PAYLOAD)
        self.assertIn("$b = Hash-SmallSource $property.Name", PAYLOAD)

    def test_only_new_report_written_no_existing_file_overwrite(self):
        self.assertIn('[IO.FileMode]::CreateNew', PAYLOAD)
        self.assertIn('[IO.FileAccess]::Write', PAYLOAD)
        self.assertIn("'RS_FOLDER_AUDIT_'", PAYLOAD)
        self.assertIn("if (-not (Safe-Item 'local_engine\\server.py'))", PAYLOAD)
        self.assertIn("'No cleanup was attempted. Send this message.'", PAYLOAD)
        self.assertEqual(PAYLOAD.count('New-Object IO.FileStream('), 1)

    def test_link_and_traversal_protection(self):
        self.assertIn('ReparsePoint', PAYLOAD)
        self.assertIn('if (Is-Link $item) { return $null }', PAYLOAD)
        self.assertIn("if ($part -eq '..')", PAYLOAD)
        self.assertIn('if (Is-Link $parent)', PAYLOAD)

    def test_live_health_uses_fixed_local_endpoint_and_only_whitelisted_fields(self):
        self.assertIn("-Uri 'http://127.0.0.1:8765/health' -TimeoutSec 3", PAYLOAD)
        self.assertIn("$h.service -eq 'retouch-studio-local-engine'", PAYLOAD)
        self.assertNotIn('startup_error', PAYLOAD)
        self.assertNotIn('ConvertTo-Json', PAYLOAD)
        self.assertEqual(len(re.findall(r'https?://', TEXT)), 1)
        self.assertIn('Send this report first.', PAYLOAD)


if __name__ == '__main__':
    unittest.main(verbosity=2)
