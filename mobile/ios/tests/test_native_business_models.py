"""Run native money-safety/DTO checks against the actual Swift models on macOS."""
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import unittest

IOS = Path(__file__).resolve().parents[1]


@unittest.skipUnless(platform.system() == "Darwin" and shutil.which("swiftc"), "Requires Apple's Swift SDK on macOS")
class NativeBusinessModelTests(unittest.TestCase):
    def test_payment_identity_capability_funding_and_api_contracts(self):
        sources = [IOS / "Twende/App/Models.swift", IOS / "Twende/App/FareIntent.swift",
                   IOS / "Twende/Native/KeychainStore.swift", IOS / "tests/native_business/main.swift"]
        with tempfile.TemporaryDirectory(prefix="twende-native-models-") as folder:
            executable = Path(folder) / "native-business-tests"
            build = subprocess.run(["swiftc", *map(str, sources), "-o", str(executable)],
                                   capture_output=True, text=True, timeout=180)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Native business safety checks passed.", result.stdout)


if __name__ == "__main__":
    unittest.main()
