"""Automatic caption transcript loading, segmentation and reconciliation (Step 3)."""

import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from apollosubtitles.captions import (
    PRESETS, SegmentationOptions, join_word_texts, load_transcript,
    normalize_words, reconcile_track, segment_transcript, segment_words,
)
from apollosubtitles.diagnostics import cue_flags
from apollosubtitles.langs import FUNC_END
from apollosubtitles.pipeline import Options
from apollosubtitles.project import (
    default_settings, new_cue, new_project, new_track, validate_project,
)
from apollosubtitles.project.diagnostics import project_diagnostics


def make_words(tokens, *, start_ms=0, step_ms=300, dur_ms=240, gaps=None):
    words = []
    cursor = start_ms
    for index, token in enumerate(tokens):
        if gaps and index in gaps:
            cursor += gaps[index]
        words.append({
            "text": token,
            "start_ms": cursor,
            "end_ms": cursor + dur_ms,
        })
        cursor += step_ms
    return words


def assert_invariants(test, words, result):
    proposals = result["proposals"]
    prepared = normalize_words(words)
    test.assertEqual(len(sum((p["words"] for p in proposals), [])), len(prepared))
    flat = [(w["text"], w["start_ms"], w["end_ms"])
            for p in proposals for w in p["words"]]
    expected = [(w["text"], w["start_ms"], w["end_ms"]) for w in prepared]
    test.assertEqual(flat, expected)
    prev_end = None
    for proposal in proposals:
        test.assertGreater(proposal["end_ms"], proposal["start_ms"])
        test.assertGreaterEqual(proposal["start_ms"], 0)
        test.assertTrue(proposal["text"].strip())
        test.assertIn(proposal["reason"], {"sentence", "clause", "pause",
                                          "length", "line-length", "duration"})
        test.assertEqual(proposal["source"], "transcription")
        if prev_end is not None:
            test.assertGreaterEqual(proposal["start_ms"], prev_end)
        prev_end = proposal["end_ms"]


class SegmenterTests(unittest.TestCase):
    def test_latin_punctuation_prefers_sentences_and_avoids_dangling_ends(self):
        text = "Welcome to our club. Fencing builds focus, speed and confidence! Are you ready to try?"
        words = make_words(text.split(), step_ms=260, dur_ms=220,
                           gaps={4: 420, 10: 420, 14: 420})
        result = segment_words(words)
        assert_invariants(self, words, result)
        proposals = result["proposals"]
        self.assertGreaterEqual(len(proposals), 3)
        ends = [p["words"][-1]["text"].rstrip(".,!?").lower() for p in proposals[:-1]]
        self.assertFalse(any(end in FUNC_END for end in ends))
        self.assertTrue(any(p["reason"] == "sentence" for p in proposals))
        joined = " ".join(p["text"].replace("\n", " ") for p in proposals)
        self.assertEqual(joined, text)

    def test_no_punctuation_still_splits_readable_groups(self):
        words = make_words([f"word{i}" for i in range(28)], step_ms=220, dur_ms=190)
        result = segment_words(words)
        assert_invariants(self, words, result)
        proposals = result["proposals"]
        self.assertGreater(len(proposals), 1)
        for proposal in proposals:
            for line in proposal["text"].splitlines():
                self.assertLessEqual(len(line), PRESETS["standard"]["max_chars"])

    def test_long_word_is_kept_and_reported(self):
        long_word = "supercalifragilisticexpialidocious" * 2
        words = [{"text": long_word, "start_ms": 500, "end_ms": 1600}]
        result = segment_words(words, SegmentationOptions(max_chars=42))
        assert_invariants(self, words, result)
        self.assertEqual(len(result["proposals"]), 1)
        self.assertEqual(result["proposals"][0]["text"], long_word)
        codes = {issue["code"] for issue in result["issues"]}
        self.assertIn("over-limit", codes)

        # Applying it to a project makes diagnostics report the over-limit cue.
        project = new_project("Long word")
        project["settings"]["captions"]["max_primary"] = 8
        track = new_track(language="en", role="primary")
        project["tracks"] = [track]
        track["cues"] = [new_cue(500, 1600, long_word,
                                 provenance="transcription")]
        validate_project(project)
        issues = project_diagnostics(project)["issues"]
        self.assertTrue(any(i["code"] == "over-limit" for i in issues))

    def test_fast_speech_keeps_all_words_and_reports_reading_speed(self):
        words = make_words([f"rapid{i}" for i in range(30)],
                           step_ms=110, dur_ms=100)
        result = segment_words(words)
        assert_invariants(self, words, result)
        codes = {issue["code"] for issue in result["issues"]}
        self.assertTrue({"reading-speed", "over-limit"} & codes)
        # Even when dense, text isn't dropped.
        self.assertEqual(sum(len(p["words"]) for p in result["proposals"]), 30)

    def test_short_utterances_respect_neighbours_and_report_too_short(self):
        words = [
            {"text": "Hi.", "start_ms": 1000, "end_ms": 1100},
            {"text": "No.", "start_ms": 1200, "end_ms": 1300},
        ]
        result = segment_words(words, SegmentationOptions(
            min_duration_ms=800, linger_ms=400, gap_ms=0))
        assert_invariants(self, words, result)
        proposals = result["proposals"]
        self.assertEqual(len(proposals), 2)
        self.assertLessEqual(proposals[0]["end_ms"], proposals[1]["start_ms"])
        self.assertEqual(proposals[1]["start_ms"], 1200)
        self.assertGreaterEqual(proposals[1]["end_ms"], 2000)
        codes = {issue["code"] for issue in result["issues"]}
        self.assertIn("too-short", codes)

    def test_cjk_punctuation_and_no_punctuation(self):
        text = "我们今天去公园玩，然后回家吃饭。今天天气很好！"
        words = [{"text": ch, "start_ms": i * 180, "end_ms": i * 180 + 160}
                 for i, ch in enumerate(text)]
        result = segment_words(words)
        assert_invariants(self, words, result)
        proposals = result["proposals"]
        self.assertGreaterEqual(len(proposals), 2)
        joined = "".join(p["text"].replace("\n", "") for p in proposals)
        self.assertEqual(joined, text)
        self.assertTrue(any(p["text"].rstrip().endswith(("。", "！"))
                            for p in proposals))
        for proposal in proposals:
            for line in proposal["text"].splitlines():
                self.assertLessEqual(len(line), PRESETS["standard"]["max_chars"])

        no_punct = "今天天气很好我们一起去公园散步然后回家吃饭大家都非常开心" * 2
        words = [{"text": ch, "start_ms": i * 130, "end_ms": i * 130 + 110}
                 for i, ch in enumerate(no_punct)]
        result = segment_words(words)
        assert_invariants(self, words, result)
        self.assertGreater(len(result["proposals"]), 1)
        self.assertEqual("".join(p["text"].replace("\n", "")
                                 for p in result["proposals"]), no_punct)

    def test_bilingual_text_joining_and_preservation(self):
        words = [
            {"text": "Hello", "start_ms": 0, "end_ms": 300},
            {"text": "世界", "start_ms": 320, "end_ms": 620},
            {"text": "，", "start_ms": 630, "end_ms": 700},
            {"text": "欢迎", "start_ms": 720, "end_ms": 1000},
            {"text": "回来", "start_ms": 1020, "end_ms": 1300},
            {"text": "。", "start_ms": 1310, "end_ms": 1380},
        ]
        self.assertEqual(join_word_texts(words), "Hello 世界，欢迎回来。")
        result = segment_words(words)
        assert_invariants(self, words, result)
        combined = "".join(p["text"].replace("\n", "") for p in result["proposals"])
        self.assertEqual(combined, "Hello 世界，欢迎回来。")

    def test_presets_and_determinism(self):
        words = make_words([f"longword{i}" for i in range(22)],
                           step_ms=200, dur_ms=170)
        compact = segment_words(words, SegmentationOptions.from_settings(
            preset="compact-social"))
        relaxed = segment_words(words, SegmentationOptions.from_settings(
            preset="relaxed-reading"))
        assert_invariants(self, words, compact)
        assert_invariants(self, words, relaxed)
        self.assertGreaterEqual(len(compact["proposals"]),
                                len(relaxed["proposals"]))
        self.assertEqual(compact["options"]["max_chars"], 30)
        self.assertEqual(relaxed["options"]["max_chars"], 38)
        again = segment_words(words, SegmentationOptions.from_settings(
            preset="compact-social"))
        self.assertEqual(compact, again)

    def test_timing_rules_after_grouping_do_not_push_neighbours(self):
        words = [
            {"text": "First.", "start_ms": 0, "end_ms": 100},
            {"text": "Second.", "start_ms": 300, "end_ms": 800},
        ]
        result = segment_words(words, SegmentationOptions(
            min_duration_ms=800, linger_ms=400, gap_ms=0))
        proposals = result["proposals"]
        self.assertEqual(len(proposals), 2)
        self.assertEqual(proposals[0]["start_ms"], 0)
        self.assertLessEqual(proposals[0]["end_ms"], 300)
        self.assertEqual(proposals[1]["start_ms"], 300)
        self.assertEqual(proposals[1]["end_ms"], 1200)

        capped = segment_words(words, SegmentationOptions(
            min_duration_ms=800, linger_ms=400), media_duration_ms=1000)
        self.assertLessEqual(capped["proposals"][-1]["end_ms"], 1000)

    def test_multiline_diagnostics_use_longest_line(self):
        opts = Options(max_primary=10)
        self.assertEqual(cue_flags("1234567890\nshort", "", 1.0, opts,
                                   False, False), [])
        flags = cue_flags("12345678901\nshort", "", 1.0, opts, False, False)
        self.assertTrue(any(f["code"] == "over-limit" for f in flags))


class TranscriptLoaderTests(unittest.TestCase):
    def test_whisper_cpp_json_with_confidence(self):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "w.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"transcription": [{
                "offsets": {"from": 1000, "to": 2500},
                "text": " Hello world!",
                "tokens": [
                    {"text": "[_BEG_]", "offsets": {"from": 0, "to": 0}},
                    {"text": " Hello", "offsets": {"from": 1000, "to": 1600}, "p": 0.9},
                    {"text": " world", "offsets": {"from": 1600, "to": 2200}, "p": 0.8},
                    {"text": "!", "offsets": {"from": 2200, "to": 2300}, "p": 0.85},
                ],
            }]}, handle)
        transcript = load_transcript(path, language="en")
        self.assertEqual(transcript["provider"], "whisper.cpp")
        self.assertEqual([w["text"] for w in transcript["words"]],
                         ["Hello", "world!"])
        self.assertAlmostEqual(transcript["words"][0]["confidence"], 0.9)

    def test_autosubs_json_and_srt_segment_fallback(self):
        tmp = tempfile.mkdtemp()
        auto = os.path.join(tmp, "a.json")
        with open(auto, "w", encoding="utf-8") as handle:
            json.dump({"language": "en", "segments": [{
                "start": 0.5, "end": 1.2, "text": "Hello there",
                "words": [
                    {"word": "Hello", "start": 0.5, "end": 0.8, "confidence": 0.92},
                    {"word": "there", "start": 0.8, "end": 1.2, "confidence": 0.7},
                ],
            }]}, handle)
        transcript = load_transcript(auto)
        self.assertEqual(transcript["provider"], "autosubs")
        self.assertEqual(transcript["language"], "en")
        self.assertEqual(transcript["words"][0]["start_ms"], 500)
        self.assertAlmostEqual(transcript["words"][0]["confidence"], 0.92)

        srt = os.path.join(tmp, "b.srt")
        with open(srt, "w", encoding="utf-8") as handle:
            handle.write("1\n00:00:01,000 --> 00:00:02,000\n你好，世界\n\n")
        transcript = load_transcript(srt, language="zh")
        self.assertEqual(transcript["provider"], "transcript-segments")
        self.assertEqual("".join(w["text"] for w in transcript["words"]),
                         "你好，世界")
        self.assertTrue(all(w["end_ms"] > w["start_ms"]
                            for w in transcript["words"]))

    def test_normalize_words_sorts_and_removes_overlaps(self):
        words = normalize_words([
            {"text": "b", "start_ms": 300, "end_ms": 500},
            {"text": "a", "start_ms": 100, "end_ms": 350},
            {"text": "c", "start_ms": 400, "end_ms": 400},
            {"text": " ", "start_ms": 0, "end_ms": 10},
        ])
        self.assertEqual([w["text"] for w in words], ["a", "b", "c"])
        self.assertGreaterEqual(words[1]["start_ms"], words[0]["end_ms"])
        self.assertGreater(words[2]["end_ms"], words[2]["start_ms"])


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.words = make_words(
            ("First sentence here. Second sentence follows. Third one ends now. "
             "Fourth line stays put.").split(),
            step_ms=260, dur_ms=220, gaps={3: 400, 6: 400, 10: 400})
        self.proposals = segment_words(self.words)["proposals"]
        self.assertGreaterEqual(len(self.proposals), 3)

    def test_first_application_then_id_stability_and_edit_preservation(self):
        cues, report = reconcile_track([], self.proposals)
        self.assertEqual(report["applied"], len(self.proposals))
        self.assertEqual(len(cues), len(self.proposals))
        for cue in cues:
            self.assertEqual(cue["provenance"], "transcription")
            self.assertFalse(cue["edited"])
        ids = [c["id"] for c in cues]

        cues[0]["text"] = "First sentence, edited."
        cues[0]["provenance"] = "edited"
        cues[0]["edited"] = True
        again, report = reconcile_track(cues, self.proposals)
        self.assertEqual(again[0]["text"], "First sentence, edited.")
        self.assertEqual(again[0]["id"], cues[0]["id"])
        self.assertEqual([c["id"] for c in again[1:]], ids[1:])
        self.assertEqual(report["retained"], 1)
        self.assertEqual(report["reused_ids"], len(self.proposals) - 1)
        self.assertIsNone(again[0].get("review"))
        # No overlap, stable order.
        for prev, cur in zip(again, again[1:]):
            self.assertLessEqual(prev["end_ms"], cur["start_ms"])

    def test_changed_neighbour_flags_retained_edit_for_review(self):
        cues, _ = reconcile_track([], self.proposals)
        cues[0]["text"] = "Edited first."
        cues[0]["provenance"] = "edited"
        cues[0]["edited"] = True
        ids = [c["id"] for c in cues]
        # Merge the second and third proposals so the retained cue's next
        # boundary changes.
        merged_words = self.proposals[1]["words"] + self.proposals[2]["words"]
        merged_words = [dict(w) for w in merged_words]
        shift = 150
        for word in merged_words:
            word["start_ms"] += shift
            word["end_ms"] += shift
        merged = {
            "start_ms": self.proposals[1]["start_ms"] + shift,
            "end_ms": self.proposals[2]["end_ms"] + shift,
            "text": self.proposals[1]["text"] + "\n" + self.proposals[2]["text"],
            "words": merged_words,
            "reason": "merged",
            "source": "transcription",
        }
        proposals = [self.proposals[0], merged] + self.proposals[3:]
        updated, report = reconcile_track(cues, proposals)
        self.assertEqual(updated[0]["text"], "Edited first.")
        self.assertEqual(updated[0]["id"], ids[0])
        self.assertEqual(updated[0]["review"]["code"], "boundary-change")
        self.assertTrue(any(r["cue_id"] == ids[0] for r in report["review"]))
        # Unrelated last cue stays untouched with the same id.
        self.assertEqual(updated[-1]["id"], ids[-1])

    def test_word_coverage_conflict_is_flagged_and_edit_retained(self):
        cues, _ = reconcile_track([], self.proposals)
        cues[0]["text"] = "Edited first."
        cues[0]["provenance"] = "edited"
        cues[0]["edited"] = True
        old_id = cues[0]["id"]
        proposals = [dict(p) for p in self.proposals]
        proposals[0] = dict(proposals[0])
        proposals[0]["words"] = [
            {**w, "text": w["text"] + "!"} for w in proposals[0]["words"]
        ]
        updated, report = reconcile_track(cues, proposals)
        self.assertEqual(updated[0]["id"], old_id)
        self.assertEqual(updated[0]["text"], "Edited first.")
        self.assertIn(updated[0]["review"]["code"], ("word-coverage", "boundary-change"))

    def test_range_regeneration_leaves_outside_cues_untouched(self):
        cues, _ = reconcile_track([], self.proposals)
        ids = [c["id"] for c in cues]
        target = cues[1]
        range_ms = {"start_ms": target["start_ms"], "end_ms": target["end_ms"]}
        updated, report = reconcile_track(cues, self.proposals, selected_range=range_ms)
        self.assertEqual(len(updated), len(cues))
        self.assertEqual(updated[0]["id"], ids[0])
        self.assertEqual(updated[-1]["id"], ids[-1])
        self.assertEqual(updated[0]["text"], cues[0]["text"])
        self.assertEqual(updated[-1]["text"], cues[-1]["text"])
        self.assertEqual(report["untouched"], len(cues) - 1)
        self.assertGreaterEqual(report["replaced"], 1)

    def test_imported_cues_are_retained_not_overwritten_by_generation(self):
        imported = {
            "id": "imported1", "start_ms": 0, "end_ms": 1000,
            "text": "Imported cue", "words": [], "speaker": None,
            "provenance": "import", "edited": False,
        }
        updated, report = reconcile_track([imported], self.proposals)
        self.assertIn("imported1", [c["id"] for c in updated])
        self.assertEqual(report["retained"], 1)

    def test_segment_transcript_wrapper(self):
        transcript = {"words": self.words, "duration_ms": 20000}
        result = segment_transcript(transcript)
        assert_invariants(self, self.words, result)
        self.assertEqual(result["word_count"], len(self.words))


if __name__ == "__main__":
    unittest.main()
