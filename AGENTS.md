# AGENTS.md

This file provides guidance to coding agents when working with code in this repository.

## Overview

This is a Jekyll/GitHub Pages site (served at `radio.fabiangeiger.com`, see `CNAME`) that hosts weekly recordings of *Barakan Beat*, a radio show by Peter Barakan. The recordings are captured automatically from Radiko and published as audio files. Each episode is published twice: the full recording in `audio/`, and a music-only version (moderator speech removed) in `audio/music/`.

## Architecture

The system has four pieces that work together:

1. **`rec_radiko_ts.sh`** — A third-party Radiko timefree recorder (by uru, MIT-licensed). It authenticates against Radiko, fetches the timefree stream, and muxes it into an `.m4a`. Treat as vendored — generally don't modify. Key options: `-s` station ID (the show airs on `INT` / InterFM), `-f` start datetime (JST), `-d` duration in minutes, `-o` output path. Recordings are named `audio/DD.MM.YYYY.m4a`.

2. **`strip_speech.py`** — Produces the music-only cut. Runs PANNs (`panns-inference`, the `Cnn14_DecisionLevelMax` AudioSet model, CPU-only torch) over the recording for speech and music probabilities every 10 ms. Speech with pauses under 3 s is cut as one stretch, so talk over a music bed goes too while singing stays. Speech only counts as talk with at least 10 s of speech in the surrounding minute, so brief voices inside a song stay, and short jingles with talk between songs stay too. Stretches of music under 10 s are dropped. The rest is crossfade-concatenated with `ffmpeg` (`XFADE` = 0.1 s). The thresholds were tuned by ear against the 29.11.2026 show. The model checkpoint (~330 MB) downloads to `~/panns_data` on first use and is cached in CI. Called as `strip_speech.py INPUT.m4a OUTPUT.m4a`; the output goes to `audio/music/DD.MM.YYYY.m4a` under the same filename as the original.

3. **`.github/workflows/record.yml`** — The orchestrator, runs every Sunday 13:05 UTC (also `workflow_dispatch`), with a 180-minute timeout to cover recording plus segmentation. It uses the credentials in `MULLVAD_WG_CONFIG` to try active Tokyo servers from Mullvad’s relay catalogue. `.github/scripts/select_mullvad_relay.py` prefers the configured endpoint, checks that Radiko’s detected area includes InterFM, and verifies a one-minute recording before selecting a server. A Tokyo server name or a Japanese IP alone does not establish Radiko listening eligibility. The Mullvad subscription is not kept permanently: the run skips cleanly when the account (`MULLVAD_ACCOUNT` secret) has expired, and fails on any other VPN problem. The recording date defaults to the latest Sunday in JST, so a delayed scheduled run still records that Sunday's show. After recording it drops the VPN, generates the music-only version, regenerates the README, commits the new files, and prunes history to the last 5 recordings using `git-filter-repo` + force-push.

4. **`README.md`** — The site's homepage. The audio player list between the `[[[cog ... ]]]` / `[[[end]]]` markers is **generated**, not hand-edited. It uses [cogapp](https://nedbatchelder.com/code/cog/) to enumerate `audio/*.m4a`, sort by date descending, and emit one `.episode` block per show with two `<audio>` elements (full and music-only) plus download links.

## Commands

Regenerate the README audio list after adding/removing recordings:

```sh
pip install cogapp
cog -r README.md
```

Record manually (requires a Japanese IP / VPN):

```sh
./rec_radiko_ts.sh -s INT -f YYYYMMDD1800 -d 120 -o audio/DD.MM.YYYY.m4a
```

Generate the music-only version:

```sh
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install panns-inference
python strip_speech.py audio/DD.MM.YYYY.m4a audio/music/DD.MM.YYYY.m4a
```

## Notes

- `_includes/head-custom.html` overrides the Jekyll theme's head to load the Plyr audio player (CDN) and style it; the `id="player*"` attributes emitted by the cog block in README.md are what Plyr binds to. The cog block emits two players per episode, so IDs run `player1`, `player2`, … two per date.
- History is intentionally rewritten by the workflow's cleanup step to avoid the repo growing unbounded with audio blobs — only the most recent 5 recordings exist in git history (originals and music-only versions are pruned together).
- `_site/` is Jekyll build output and is not tracked.
