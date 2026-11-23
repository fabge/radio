import configparser
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path


def tokyo_relays(relays, preferred_endpoint):
    candidates = [relay for relay in relays if relay["active"] and relay["location"] == "jp-tyo"]
    return sorted(candidates, key=lambda relay: f"{relay['ipv4_addr_in']}:51820" != preferred_endpoint)


def interfm_available():
    with urllib.request.urlopen("https://radiko.jp/area", timeout=20) as response:
        area = re.search(r'class="([^"]+)"', response.read().decode()).group(1)
    if area == "OUT":
        return area, False
    with urllib.request.urlopen(f"https://radiko.jp/v3/station/list/{area}.xml", timeout=20) as response:
        stations = ET.fromstring(response.read())
    return area, stations.find("station[id='INT']") is not None


def wait_for_handshake():
    for _ in range(30):
        result = subprocess.run(["sudo", "wg", "show", "wg0", "latest-handshakes"], capture_output=True, text=True, check=True)
        if any(int(line.split()[1]) > 0 for line in result.stdout.splitlines()):
            return True
        time.sleep(1)
    return False


def select_relay(config, relays, recording_date, output):
    recorder = Path(__file__).resolve().parents[2] / "rec_radiko_ts.sh"
    with tempfile.TemporaryDirectory(prefix="radiko-vpn-") as directory:
        config_path = Path(directory) / "wg0.conf"
        probe_path = Path(directory) / "probe.m4a"
        for relay in tokyo_relays(relays, config["Peer"]["Endpoint"]):
            print(f"Trying Mullvad relay {relay['hostname']} ({relay['ipv4_addr_in']})", flush=True)
            config["Peer"]["PublicKey"] = relay["public_key"]
            config["Peer"]["Endpoint"] = f"{relay['ipv4_addr_in']}:51820"
            with config_path.open("w") as file:
                config.write(file)
            config_path.chmod(0o600)
            subprocess.run(["sudo", "install", "-d", "-m", "700", "/etc/wireguard"], check=True)
            subprocess.run(["sudo", "install", "-m", "600", str(config_path), "/etc/wireguard/wg0.conf"], check=True)
            selected = False
            try:
                subprocess.run(["sudo", "wg-quick", "up", "wg0"], check=True)
                if not wait_for_handshake():
                    print("No WireGuard handshake; trying the next relay.", flush=True)
                    continue
                area, available = interfm_available()
                print(f"Radiko area: {area}; InterFM available: {available}", flush=True)
                if not available:
                    continue
                subprocess.run(
                    [str(recorder), "-s", "INT", "-f", f"{recording_date}1800", "-d", "1", "-o", str(probe_path)],
                    check=True,
                    timeout=120,
                )
                selected = True
                output.write("connected=true\n")
                print(f"Selected {relay['hostname']}: InterFM recording probe succeeded.", flush=True)
                return relay["hostname"]
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired, urllib.error.URLError, TimeoutError) as error:
                print(f"Relay {relay['hostname']} failed: {error}", flush=True)
            finally:
                if not selected:
                    subprocess.run(["sudo", "wg-quick", "down", "wg0"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    raise RuntimeError("No active Tokyo Mullvad relay could record InterFM. Check the device key, subscription, and Radiko availability.")


def main():
    config = configparser.ConfigParser(interpolation=None)
    config.optionxform = str
    config.read_string(os.environ["MULLVAD_WG_CONFIG"])
    with urllib.request.urlopen("https://api.mullvad.net/app/v1/relays", timeout=30) as response:
        relays = json.load(response)["wireguard"]["relays"]
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        select_relay(config, relays, os.environ["RECORDING_DATE"], output)


if __name__ == "__main__":
    main()
