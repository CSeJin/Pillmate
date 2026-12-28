"""config/.env 로딩 순서 (PILLMATE_ENV=local 이면 config/.env.local 우선)."""
import unittest
from unittest.mock import patch

from agents.core import config
class EnvFilesTests(unittest.TestCase):
    @patch.dict("os.environ", {}, clear=True)
    def test_default_reads_config_env_then_legacy_root(self):
        self.assertEqual(config.env_files(), config.ENV_FILES)
        self.assertEqual(config.env_files()[0].parts[-2:], ("config", ".env"))

    @patch.dict("os.environ", {"PILLMATE_ENV": "local"}, clear=True)
    def test_local_reads_env_local_first(self):
        files = config.env_files()
        self.assertEqual(files[0], config.LOCAL_ENV_FILE)
        self.assertEqual(files[1:], config.ENV_FILES)


if __name__ == "__main__":
    unittest.main()
