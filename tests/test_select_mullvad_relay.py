import configparser
import contextlib
import importlib.util
import io
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("select_mullvad_relay", Path(__file__).resolve().parents[1] / ".github/scripts/select_mullvad_relay.py")
selector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(selector)


def relay(hostname, address, active=True, location="jp-tyo"):
    return {"hostname": hostname, "ipv4_addr_in": address, "public_key": hostname + "-key", "active": active, "location": location}


class RelaySelectionTests(unittest.TestCase):
    def setUp(self):
        self.config = configparser.ConfigParser(interpolation=None)
        self.config.optionxform = str
        self.config.read_dict({"Interface": {"PrivateKey": "test-device-key", "Address": "10.0.0.2/32"}, "Peer": {"Endpoint": "192.0.2.1:51820", "PublicKey": "test-server-key"}})
        self.relays = [relay("first", "192.0.2.1"), relay("second", "192.0.2.2")]

    def test_prefers_configured_active_tokyo_server(self):
        relays = [relay("inactive", "192.0.2.3", active=False), relay("osaka", "192.0.2.4", location="jp-osa"), *self.relays]
        self.assertEqual([item["hostname"] for item in selector.tokyo_relays(relays, "192.0.2.2:51820")], ["second", "first"])

    def test_retired_configured_server_does_not_prevent_selection(self):
        self.assertEqual(selector.tokyo_relays(self.relays, "192.0.2.99:51820"), self.relays)

    def test_checks_interfm_in_radikos_detected_area(self):
        responses = [contextlib.nullcontext(io.BytesIO(b'document.write(\'<span class="JP27">OSAKA JAPAN</span>\');')), contextlib.nullcontext(io.BytesIO(b"<stations><station><id>802</id></station></stations>"))]
        with patch.object(selector.urllib.request, "urlopen", side_effect=responses) as request:
            self.assertEqual(selector.interfm_available(), ("JP27", False))
        self.assertEqual(request.call_args_list[1].args[0], "https://radiko.jp/v3/station/list/JP27.xml")

    def test_accepts_area_with_interfm(self):
        responses = [contextlib.nullcontext(io.BytesIO(b'document.write(\'<span class="JP13">TOKYO JAPAN</span>\');')), contextlib.nullcontext(io.BytesIO(b"<stations><station><id>INT</id></station></stations>"))]
        with patch.object(selector.urllib.request, "urlopen", side_effect=responses):
            self.assertEqual(selector.interfm_available(), ("JP13", True))

    def test_outside_japan_does_not_request_station_list(self):
        with patch.object(selector.urllib.request, "urlopen", return_value=contextlib.nullcontext(io.BytesIO(b'document.write(\'<span class="OUT">GERMANY</span>\');'))) as request:
            self.assertEqual(selector.interfm_available(), ("OUT", False))
        request.assert_called_once()

    def test_falls_back_from_wrong_region_and_preserves_device_key(self):
        output = io.StringIO()
        with patch.object(selector.subprocess, "run") as run, patch.object(selector, "wait_for_handshake", return_value=True), patch.object(selector, "interfm_available", side_effect=[("JP27", False), ("JP13", True)]):
            self.assertEqual(selector.select_relay(self.config, self.relays, "20261122", output), "second")
        self.assertEqual(output.getvalue(), "connected=true\n")
        self.assertEqual(self.config["Interface"]["PrivateKey"], "test-device-key")
        self.assertEqual(self.config["Peer"]["Endpoint"], "192.0.2.2:51820")
        commands = [call.args[0] for call in run.call_args_list]
        self.assertEqual(commands.count(["sudo", "wg-quick", "down", "wg0"]), 1)
        probes = [command for command in commands if command[0].endswith("rec_radiko_ts.sh")]
        self.assertEqual(len(probes), 1)
        self.assertEqual(probes[0][1:7], ["-s", "INT", "-f", "202611221800", "-d", "1"])

    def test_failed_stream_probe_tries_next_server(self):
        def run(command, **kwargs):
            if command[0].endswith("rec_radiko_ts.sh") and self.config["Peer"]["Endpoint"] == "192.0.2.1:51820":
                raise subprocess.CalledProcessError(1, command)

        with patch.object(selector.subprocess, "run", side_effect=run), patch.object(selector, "wait_for_handshake", return_value=True), patch.object(selector, "interfm_available", return_value=("JP13", True)):
            self.assertEqual(selector.select_relay(self.config, self.relays, "20261122", io.StringIO()), "second")

    def test_all_failed_handshakes_clean_up_and_fail(self):
        output = io.StringIO()
        with (
            patch.object(selector.subprocess, "run") as run,
            patch.object(selector, "wait_for_handshake", return_value=False),
            patch.object(selector, "interfm_available") as available,
            self.assertRaisesRegex(RuntimeError, "No active Tokyo Mullvad relay"),
        ):
            selector.select_relay(self.config, self.relays, "20261122", output)
        self.assertEqual(output.getvalue(), "")
        available.assert_not_called()
        self.assertEqual([call.args[0] for call in run.call_args_list].count(["sudo", "wg-quick", "down", "wg0"]), 2)


if __name__ == "__main__":
    unittest.main()
