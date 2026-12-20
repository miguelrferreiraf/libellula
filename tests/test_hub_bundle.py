from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from src.libellula import hub_bundle


class HubBundleTest(unittest.TestCase):
    def test_read_token_pins_revision_and_checks_manifest_before_load(self):
        hub = SimpleNamespace(
            HfApi=Mock(return_value=SimpleNamespace(
                whoami=lambda: {"auth": {"accessToken": {"role": "read"}}}
            )),
            snapshot_download=Mock(return_value="snapshot"),
        )
        with (
            patch.dict("os.environ", {hub_bundle.TOKEN_ENV: "read-test-key"}),
            patch.dict("sys.modules", {"huggingface_hub": hub}),
            patch.object(hub_bundle, "digest", return_value=hub_bundle.MANIFEST_SHA256),
            patch.object(hub_bundle, "load_bundle") as load,
        ):
            self.assertIs(hub_bundle.download_bundle(Path("cache")), load.return_value)
            self.assertEqual(hub.snapshot_download.call_args.kwargs["revision"], hub_bundle.REVISION)
            self.assertEqual(hub.snapshot_download.call_args.kwargs["token"], "read-test-key")
            load.assert_called_once_with(Path("snapshot/v1"))

    def test_write_token_cannot_download_models_for_worker(self):
        hub = SimpleNamespace(
            HfApi=Mock(return_value=SimpleNamespace(
                whoami=lambda: {"auth": {"accessToken": {"role": "write"}}}
            )),
            snapshot_download=Mock(),
        )
        with (
            patch.dict("os.environ", {hub_bundle.TOKEN_ENV: "write-test-key"}),
            patch.dict("sys.modules", {"huggingface_hub": hub}),
        ):
            with self.assertRaisesRegex(ValueError, "papel Read"):
                hub_bundle.download_bundle(Path("cache"))
        hub.snapshot_download.assert_not_called()

    def test_rejects_changed_manifest_before_deserializing(self):
        hub = SimpleNamespace(
            HfApi=Mock(return_value=SimpleNamespace(
                whoami=lambda: {"auth": {"accessToken": {"role": "read"}}}
            )),
            snapshot_download=Mock(return_value="snapshot"),
        )
        with (
            patch.dict("os.environ", {hub_bundle.TOKEN_ENV: "read-test-key"}),
            patch.dict("sys.modules", {"huggingface_hub": hub}),
            patch.object(hub_bundle, "digest", return_value="incorrect"),
            patch.object(hub_bundle, "load_bundle") as load,
        ):
            with self.assertRaisesRegex(ValueError, "manifesto"):
                hub_bundle.download_bundle(Path("cache"))
        load.assert_not_called()
