"""Offline tests for the download retry and checksum paths."""
import hashlib
import io
import unittest
from urllib.error import HTTPError, URLError

from fetch_sram_views import BACKOFF, fetch_verified

DATA = b"sample SRAM view"
ITEM = {"url": "https://example.invalid/view.v", "sha256": hashlib.sha256(DATA).hexdigest()}


def http(code):
    return HTTPError(ITEM["url"], code, "test response", None, None)


class FetchTests(unittest.TestCase):
    def fetch(self, *replies):
        self.calls, self.delays = [], []
        responses = iter(replies)

        def opener(url, *, timeout):
            self.calls.append((url, timeout))
            reply = next(responses)
            if isinstance(reply, Exception):
                raise reply
            return io.BytesIO(reply)

        return fetch_verified("view.v", ITEM, opener=opener, sleep=self.delays.append)

    def test_transient_defects_recover(self):
        self.assertEqual(self.fetch(http(503), URLError(ConnectionResetError()), DATA), DATA)
        self.assertEqual(self.delays, [1, 2])
        self.assertEqual(self.calls, [(ITEM["url"], 60)] * 3)

    def test_retry_exhaustion_is_loud(self):
        with self.assertRaisesRegex(SystemExit, "view.v after 4 attempt.*503"):
            self.fetch(*(http(503) for _ in range(4)))
        self.assertEqual(self.delays, list(BACKOFF))

    def test_404_is_not_retried(self):
        with self.assertRaisesRegex(SystemExit, "view.v after 1 attempt.*404"):
            self.fetch(http(404))
        self.assertEqual(self.delays, [])

    def test_retry_does_not_bypass_checksum(self):
        with self.assertRaisesRegex(SystemExit, "Checksum mismatch: view.v"):
            self.fetch(http(503), b"deliberately damaged view")
        self.assertEqual(self.delays, [1])


if __name__ == "__main__":
    unittest.main()
