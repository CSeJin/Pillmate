"""CHAT_MAX_WORKERS: 엔진 프로세스 수 (#174)."""
import unittest
from unittest.mock import patch

from backend.services import chat_worker


class MaxWorkersTests(unittest.TestCase):
    def test_default_two(self):
        with patch.dict('os.environ', {}, clear=True):
            self.assertEqual(chat_worker._max_workers(), 2)

    def test_env_one(self):
        with patch.dict('os.environ', {'CHAT_MAX_WORKERS': '1'}):
            self.assertEqual(chat_worker._max_workers(), 1)

    def test_invalid_or_zero(self):
        with patch.dict('os.environ', {'CHAT_MAX_WORKERS': 'x'}):
            self.assertEqual(chat_worker._max_workers(), 2)
        with patch.dict('os.environ', {'CHAT_MAX_WORKERS': '0'}):
            self.assertEqual(chat_worker._max_workers(), 1)


if __name__ == '__main__':
    unittest.main()
