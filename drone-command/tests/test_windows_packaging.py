"""Static checks; Windows execution still needs testing on an actual Windows PC."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]

class WindowsPackagingTest(unittest.TestCase):
    def test_batch_files_reference_present_game_files(self):
        for name in ('INSTALL_WINDOWS.bat', 'START_SOLO.bat', 'START_LAN.bat'):
            data = (ROOT / name).read_bytes()
            self.assertIn(b'\r\n', data, name)
            self.assertNotIn(b'\n', data.replace(b'\r\n', b''), name)
        for name in ('index.html', 'game.js', 'server.py', 'assets/terrain-donetsk.png'):
            self.assertTrue((ROOT / name).is_file(), name)

    def test_installer_and_launchers_are_distinct(self):
        installer = (ROOT / 'INSTALL_WINDOWS.bat').read_text()
        solo = (ROOT / 'START_SOLO.bat').read_text()
        lan = (ROOT / 'START_LAN.bat').read_text()
        self.assertIn('%LOCALAPPDATA%', installer)
        self.assertIn('START_SOLO.bat', installer)
        self.assertIn('START_LAN.bat', installer)
        self.assertIn('index.html', solo)
        self.assertNotIn('python.exe', solo.lower())
        self.assertIn('py -3', lan)
        self.assertIn('WindowsApps', lan)
        self.assertIn('python.org/downloads/windows/', lan)
        self.assertIn('if defined PYTHON_EXE goto usepython', lan)

if __name__ == '__main__':
    unittest.main()
