#!/usr/bin/env python3
"""Produce a music-only version of a recording by cutting moderator speech.

PANNs (an AudioSet sound-event model) gives a speech probability every 10 ms.
Speech with short pauses between words is cut as one stretch, so talk over a
music bed goes with it, while singing does not count as speech. Isolated bursts
of speech with little talk around them are voices within a song and stay. The
remaining music is crossfade-concatenated.

Usage: strip_speech.py INPUT.m4a OUTPUT.m4a
"""

import subprocess
import sys

import numpy as np

RATE = 32000
FPS = 100  # PANNs frames per second
SPEECH = 0.4  # speech probability above which the moderator is talking
SMOOTH = 1.0  # speech probability is averaged over this window (seconds)
TALK_WINDOW = 60.0  # speech counts as talk only with at least TALK_DENSITY seconds of speech in this window (seconds)
TALK_DENSITY = 10.0
TALK_GAP = 3.0  # pauses in talk shorter than this are cut with it (seconds)
PAD = 0.3  # extra margin cut around talk (seconds)
MIN_MUSIC = 10.0  # shorter stretches between talk are dropped (seconds)
XFADE = 0.1  # crossfade between kept stretches (seconds)


def runs(mask):
    edges = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    return zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1), strict=True)


def fill_gaps(mask, seconds):
    filled = mask.copy()
    for start, end in runs(~mask):
        if start > 0 and end < len(mask) and end - start < seconds * FPS:
            filled[start:end] = True
    return filled


def probabilities(src):
    from panns_inference import SoundEventDetection, labels

    audio = np.frombuffer(
        subprocess.run(
            ["ffmpeg", "-v", "error", "-i", src, "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"],
            check=True,
            capture_output=True,
        ).stdout,
        np.float32,
    )
    sed = SoundEventDetection(device="cpu")
    chunk = 60 * RATE
    frames = np.concatenate(
        [sed.inference(audio[None, i : i + chunk])[0][: len(audio[i : i + chunk]) // (RATE // FPS)] for i in range(0, len(audio), chunk)],
    )
    return frames[:, labels.index("Speech")]


def music_intervals(speech):
    if len(speech) == 0:
        return []
    window = min(len(speech), int(SMOOTH * FPS))
    speaking = np.convolve(speech, np.ones(window) / window, "same") > SPEECH
    talk_window = min(len(speaking), int(TALK_WINDOW * FPS))
    density = np.convolve(speaking, np.ones(talk_window), "same") / FPS
    talk = fill_gaps(speaking & (density >= TALK_DENSITY), TALK_GAP)
    pad = int(PAD * FPS)
    talk = np.convolve(talk, np.ones(2 * pad + 1), "same") > 0
    return [(start / FPS, end / FPS) for start, end in runs(~talk) if end - start >= MIN_MUSIC * FPS]


def build_filter_complex(kept):
    if not kept:
        raise ValueError("No music intervals detected")

    lines = [f"[0:a]atrim=start={s:.2f}:end={e:.2f},asetpts=PTS-STARTPTS[a{i}]" for i, (s, e) in enumerate(kept)]
    prev = "a0"
    for i in range(1, len(kept)):
        lines.append(f"[{prev}][a{i}]acrossfade=d={XFADE}[x{i}]")
        prev = f"x{i}"
    return ";".join(lines), prev


def main(src, dst):
    kept = music_intervals(probabilities(src))
    if not kept:
        raise RuntimeError(f"No music intervals detected in {src}")

    filter_complex, out_label = build_filter_complex(kept)
    subprocess.run(
        ["ffmpeg", "-y", "-i", src, "-filter_complex", filter_complex, "-map", f"[{out_label}]", "-c:a", "aac", "-b:a", "64k", dst],
        check=True,
    )


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
