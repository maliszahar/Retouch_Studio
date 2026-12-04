"""Static Windows BAT/PowerShell contracts, not a Windows execution claim."""
from pathlib import Path
import hashlib
import json
import re
import unittest
from urllib.parse import quote
import zipfile

ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
BAT=HERE/'DOWNLOAD_SKIN_MODELS_1.0.0.bat'
DATA=BAT.read_bytes()
TEXT=DATA.decode('utf-8')
HEADER,BODY=TEXT.rsplit('# POWERSHELL_PAYLOAD',1)
SPECS=re.findall(r"Name = '([^']+)'; Bytes = (\d+); SHA256 = '([a-f0-9]{64})'; URL = '([^']+)'",BODY)


class DownloaderContracts(unittest.TestCase):
    def test_windows_wrapper_unicode_paths_exit_code_and_payload(self):
        self.assertTrue(DATA.startswith(b'@echo off\r\n'))
        self.assertNotIn(b'\n',DATA.replace(b'\r\n',b''))
        self.assertIn('setlocal DisableDelayedExpansion',HEADER)
        self.assertIn('set "RS_SKIN_DOWNLOADER=%~f0"',HEADER)
        self.assertIn('$env:RS_SKIN_DOWNLOADER',HEADER)
        self.assertIn('[Text.Encoding]::UTF8',HEADER)
        self.assertIn('LastIndexOf',HEADER)
        self.assertIn('set "RS_SKIN_EXIT=%ERRORLEVEL%"',HEADER)
        self.assertIn('exit /b %RS_SKIN_EXIT%',HEADER)
        self.assertIn('pause',HEADER)
        self.assertIn("[IO.Directory]::Exists('D:\\')",BODY)
        self.assertIn("$Target = 'D:\\model AI fotoshop'",BODY)

    def test_exact_models_match_reviewed_source_and_content_hashes(self):
        manifest=json.loads((ROOT/'research/skin/candidate_probe.json').read_text())
        self.assertEqual(len(SPECS),3)
        for variant in ['large','small']:
            source=next(m for m in manifest['models'] if f' {variant} ' in m['name'])
            name,length,sha,url=next(s for s in SPECS if f'_{variant}_' in s[0])
            self.assertEqual(int(length),source['bytes'])
            self.assertEqual(sha,source['sha256'])
            self.assertEqual(name,f'skin_deeplabv3plus_{variant}_1366.onnx')
            expected=f"https://github.com/Kazuhito00/Skin-Clothes-Hair-Segmentation-using-SMP/raw/{manifest['revision']}/"+quote(source['path'],safe='/')
            self.assertEqual(url,expected)
            self.assertNotIn('/main/',url)
            self.assertNotIn('latest',url)

    def test_license_is_pinned_and_verified_not_an_unchecked_download(self):
        name,length,sha,url=SPECS[2]
        self.assertTrue(name.endswith('LICENSE_MIT.txt'))
        self.assertEqual(int(length),1074)
        self.assertEqual(sha,'7b4083825d2303f6af578909d409290f222f3b7cf287258e00c04cf79ec48dd0')
        self.assertTrue(url.endswith('/043fc08bf0ed845b36485a115085104c6459cbc4/LICENSE'))

    def test_all_existing_destinations_checked_before_network(self):
        check=BODY.index('# Check ALL existing destinations')
        download=BODY.index('Invoke-WebRequest')
        self.assertLess(check,download)
        first=BODY.index('foreach ($spec in $Files)',check)
        preflight=BODY[check:BODY.index('foreach ($spec in $Files)',first+1)]
        self.assertIn('Test-VerifiedFile $path $spec',preflight)
        verify=BODY[BODY.index('function Test-VerifiedFile'):BODY.index('\ntry {')]
        self.assertIn('throw',verify)
        self.assertIn('$item.PSIsContainer',verify)
        self.assertIn('$item.Length -ne $Spec.Bytes',verify)
        self.assertIn('Get-FileHash',verify)
        self.assertIn('$hash -ne $Spec.SHA256',verify)

    def test_partial_is_unique_and_only_verified_bytes_are_promoted(self):
        for fragment in ["[Guid]::NewGuid()","'.part'",'[IO.FileMode]::CreateNew','-OutFile $partial',
                         'if ($item.Length -ne $spec.Bytes)','if ($hash -ne $spec.SHA256)']:
            self.assertIn(fragment,BODY)
        move=BODY.index('[IO.File]::Move($partial, $path)')
        self.assertLess(BODY.index('if ($hash -ne $spec.SHA256)'),move)
        self.assertLess(BODY.index('if ($item.Length -ne $spec.Bytes)'),move)
        self.assertNotIn('-Force',BODY)
        self.assertNotIn('Move-Item',BODY)

    def test_no_deletion_recursion_registry_installs_or_photo_access(self):
        for pattern in [r'(?i)Remove-Item',r'(?i)File\]::Delete',r'(?i)Directory\]::Delete',
                        r'(?i)\b(del|erase|rmdir|pip|python|curl|reg)\b',r'(?i)-Recurse',
                        r'(?i)Invoke-Expression',r'(?i)Start-Process',r'(?i)HKCU:',r'(?i)HKLM:']:
            self.assertNotRegex(BODY,pattern)
        self.assertEqual(BODY.count('Invoke-WebRequest'),1)
        self.assertIn('-UseBasicParsing',BODY)
        self.assertIn('-TimeoutSec 300',BODY)
        self.assertIn('Tls12',BODY)
        self.assertNotIn('Authorization',BODY)

    def test_failure_is_nonzero_success_only_after_final_validation(self):
        self.assertIn('exit 1',BODY)
        self.assertIn('exit 0',BODY)
        final=BODY.rindex('foreach ($spec in $Files)')
        success=BODY.index('УСПІХ:')
        self.assertLess(final,success)
        self.assertIn('Test-VerifiedFile',BODY[final:success])
        self.assertIn('throw',BODY[final:success])

    def test_zip_contains_exact_bat_no_model_weights(self):
        archive=ROOT/'Retouch_Skin_Model_Downloader_1.0.0.zip'
        with zipfile.ZipFile(archive) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(sorted(z.namelist()),['DOWNLOAD_SKIN_MODELS_1.0.0.bat','README_uk.md'])
            self.assertEqual(z.read(BAT.name),DATA)
            self.assertEqual(z.read('README_uk.md'),(HERE/'README_uk.md').read_bytes())


if __name__=='__main__':unittest.main(verbosity=2)
