"""The update check only offers releases newer than the running version."""

import unittest
from unittest import mock

from src import utils


class UpdateCheckTests(unittest.TestCase):
    def _check(self, latest, current="v4.5.1"):
        response = mock.Mock(status_code=200)
        response.json.return_value = {"tag_name": latest}
        with mock.patch.object(
            utils.requests, "get", return_value=response
        ), mock.patch.object(utils, "CURRENT_VERSION", current):
            return utils.check_for_updates()

    def test_older_or_same_release_is_not_an_update(self):
        for latest in ("v4.4.2", "v4.5", "v4.5.1", "4.5.1.0"):
            with self.subTest(latest=latest):
                self.assertEqual((False, latest), self._check(latest))

    def test_newer_release_is_an_update(self):
        for latest in ("v4.5.2", "v4.6", "v4.10", "v5"):
            with self.subTest(latest=latest):
                self.assertEqual((True, latest), self._check(latest))


if __name__ == "__main__":
    unittest.main()
