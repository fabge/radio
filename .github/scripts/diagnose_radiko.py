import base64
import datetime
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET


def request(url, headers):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()


def main():
    date = datetime.date.fromisoformat(os.environ["BROADCAST_DATE"])
    start = date.strftime("%Y%m%d") + "180000"
    end = date.strftime("%Y%m%d") + "180500"
    print(subprocess.check_output(["ffmpeg", "-version"], text=True).splitlines()[0], flush=True)

    headers = {
        "X-Radiko-App": "pc_html5",
        "X-Radiko-App-Version": "0.0.1",
        "X-Radiko-Device": "pc",
        "X-Radiko-User": "dummy_user",
    }
    for host in ("radiko.jp", "api.radiko.jp"):
        print(f"\nAuthentication host: {host}", flush=True)
        status, auth_headers, _ = request(f"https://{host}/v2/api/auth1", headers)
        print(f"auth1 HTTP {status}", flush=True)
        if status != 200:
            continue
        token = auth_headers["X-Radiko-AuthToken"]
        print(f"::add-mask::{token}", flush=True)
        offset = int(auth_headers["X-Radiko-KeyOffset"])
        length = int(auth_headers["X-Radiko-KeyLength"])
        partial = base64.b64encode(b"bcd151073c03b352e1ef2fd66c32209da9ca0afa"[offset : offset + length]).decode()
        status, _, body = request(
            f"https://{host}/v2/api/auth2",
            {
                **headers,
                "X-Radiko-AuthToken": token,
                "X-Radiko-PartialKey": partial,
            },
        )
        area = body.decode().strip().split(",")[0]
        print(f"auth2 HTTP {status}; Japanese area recognized: {bool(re.fullmatch(r'JP[0-9]+', area))}", flush=True)
        if status != 200 or not re.fullmatch(r"JP[0-9]+", area):
            continue
        print(f"Listening area: {area}", flush=True)

        status, _, body = request(f"https://{host}/v3/station/stream/pc_html5/INT.xml", {})
        print(f"stream discovery HTTP {status}", flush=True)
        if status != 200:
            continue
        streams = ET.fromstring(body).findall("url[@timefree='1'][@areafree='0']/playlist_create_url")
        stream_headers = {"X-Radiko-Authtoken": token, "X-Radiko-AreaId": area}
        for stream in streams:
            url = f"{stream.text}?station_id=INT&start_at={start}&ft={start}&seek={start}&end_at={end}&to={end}&l=300&lsid={uuid.uuid4().hex}&type=c"
            status, response_headers, body = request(url, stream_headers)
            print(f"{urllib.parse.urlparse(url).hostname}: direct HTTP {status}; HLS playlist: {body.startswith(b'#EXTM3U')}", flush=True)
            if status != 200:
                print(f"Response server: {response_headers.get('Server')}; content type: {response_headers.get('Content-Type')}", flush=True)
                error_body = body.decode(errors="replace").replace(token, "[token]")
                print("Response body: " + re.sub(r"https?://\S+", "[URL]", error_body)[:1000], flush=True)
            ffmpeg_headers = "".join(f"{key}: {value}\r\n" for key, value in stream_headers.items())
            try:
                result = subprocess.run(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-loglevel",
                        "error",
                        "-fflags",
                        "+discardcorrupt",
                        "-headers",
                        ffmpeg_headers,
                        "-http_seekable",
                        "0",
                        "-seekable",
                        "0",
                        "-i",
                        url,
                        "-t",
                        "5",
                        "-c:a",
                        "copy",
                        "-vn",
                        "-f",
                        "null",
                        "-",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
            except subprocess.TimeoutExpired:
                print("FFmpeg timed out after 90 seconds", flush=True)
                continue
            print(f"FFmpeg exit status: {result.returncode}", flush=True)
            if result.stderr:
                print(re.sub(r"https?://\S+", "[stream URL]", result.stderr.replace(token, "[token]")), flush=True)


if __name__ == "__main__":
    main()
