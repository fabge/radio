import unittest
from unittest import mock

import numpy as np

import strip_speech


class StripSpeechTests(unittest.TestCase):
    def test_pure_music_is_kept_whole(self):
        speech = np.zeros(30 * strip_speech.FPS, dtype=np.float32)
        intervals = strip_speech.music_intervals(speech)
        self.assertEqual(intervals, [(0.0, 30.0)])

    def test_long_moderator_talk_is_cut_with_padding(self):
        # 20s music, 20s talk, 20s music
        fps = strip_speech.FPS
        speech = np.zeros(60 * fps, dtype=np.float32)
        speech[20 * fps : 40 * fps] = 0.9
        intervals = strip_speech.music_intervals(speech)
        self.assertEqual(len(intervals), 2)
        self.assertLess(intervals[0][1], 20.0)
        self.assertGreater(intervals[1][0], 40.0)

    def test_isolated_short_voice_in_song_is_kept(self):
        # 60s song with a 4s spoken phrase (< TALK_DENSITY=10s)
        fps = strip_speech.FPS
        speech = np.zeros(60 * fps, dtype=np.float32)
        speech[28 * fps : 32 * fps] = 0.9
        intervals = strip_speech.music_intervals(speech)
        self.assertEqual(intervals, [(0.0, 60.0)])

    def test_short_music_between_talk_blocks_is_dropped(self):
        # 20s music, 15s talk, 5s jingle (< MIN_MUSIC=10s), 15s talk, 20s music
        fps = strip_speech.FPS
        speech = np.zeros(75 * fps, dtype=np.float32)
        speech[20 * fps : 35 * fps] = 0.9
        speech[40 * fps : 55 * fps] = 0.9
        intervals = strip_speech.music_intervals(speech)
        self.assertEqual(len(intervals), 2)
        self.assertLess(intervals[0][1], 20.0)
        self.assertGreater(intervals[1][0], 55.0)

    def test_all_speech_returns_empty(self):
        speech = np.ones(30 * strip_speech.FPS, dtype=np.float32)
        self.assertEqual(strip_speech.music_intervals(speech), [])

    def test_build_filter_complex_handles_empty_single_and_multi(self):
        with self.assertRaises(ValueError):
            strip_speech.build_filter_complex([])

        single_filter, single_label = strip_speech.build_filter_complex([(0.0, 20.0)])
        self.assertEqual(single_label, "a0")
        self.assertNotIn("acrossfade", single_filter)

        multi_filter, multi_label = strip_speech.build_filter_complex([(0.0, 20.0), (40.0, 60.0)])
        self.assertEqual(multi_label, "x1")
        self.assertIn("[a0][a1]acrossfade=d=0.1[x1]", multi_filter)

    def test_main_raises_without_invoking_ffmpeg_on_empty_music(self):
        with (
            mock.patch.object(strip_speech, "probabilities", return_value=np.ones(30 * strip_speech.FPS, dtype=np.float32)),
            mock.patch.object(strip_speech.subprocess, "run") as run_mock,
        ):
            with self.assertRaises(RuntimeError):
                strip_speech.main("in.m4a", "out.m4a")
            run_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
