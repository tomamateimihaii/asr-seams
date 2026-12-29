import unittest

from asr_seams.align import join
from asr_seams.models import Clip, Word


def clip(name, offset, *records):
    words = tuple(Word(text, a, b, name, i) for i, (text, a, b) in enumerate(records))
    return Clip(name, offset, 2000, words)


class AlignmentTests(unittest.TestCase):
    def test_normalization_keeps_original_timing_spelling_and_provenance(self):
        a = clip("a", 0, ("“CAFÉ,”", 940, 1220), ("next", 1700, 1990))
        b = clip("b", 1000, ("cafe\u0301", 1010, 1210), ("Next!", 1720, 2040))
        result = join([a, b])
        self.assertEqual(result.input_words, 4)
        self.assertEqual(result.words, (a.words[0], b.words[1]))
        self.assertEqual([m.kept for m in result.matches], ["a", "b"])
        self.assertEqual([m.shift_ms for m in result.matches], [30, 35])
        self.assertEqual(result.unresolved, 0)

    def test_numeric_meaning_survives_normalization(self):
        for token in ("-5", "$5", "5%", ".5", "<5", ">5"):
            with self.subTest(token=token):
                a = clip("a", 0, (token, 1200, 1400))
                b = clip("b", 1000, ("5", 1200, 1400))
                self.assertEqual(join([a, b]).unresolved, 1)

    def test_timing_tolerance_is_inclusive(self):
        clips = [clip("a", 0, ("go", 1050, 1600)), clip("b", 1000, ("go", 1300, 1850))]
        self.assertEqual(len(join(clips, tolerance_ms=250).matches), 1)
        self.assertEqual(join(clips, tolerance_ms=249).unresolved, 1)

    def test_closest_of_two_repeated_words_wins_a_single_match(self):
        a = clip("a", 0, ("go", 1000, 1260), ("go", 1260, 1550))
        b = clip("b", 1000, ("go", 1210, 1550))
        result = join([a, b])
        self.assertEqual(result.matches[0].left.index, 1)
        self.assertEqual(result.reviews[0].left, (a.words[0],))
        self.assertEqual(len(result.words), 2)

    def test_alignment_prefers_two_ordered_matches_over_one_closer_match(self):
        a = clip("a", 0, ("go", 1000, 1300), ("go", 1300, 1600))
        b = clip("b", 1000, ("go", 1290, 1550), ("go", 1550, 1830))
        result = join([a, b])
        self.assertEqual([(m.left.index, m.right.index) for m in result.matches], [(0, 0), (1, 1)])
        self.assertEqual(result.unresolved, 0)

    def test_adjacent_identical_words_are_retained_in_order(self):
        a = clip("a", 0, ("go", 1300, 1500))
        b = clip("b", 1000, ("go", 1100, 1300))
        result = join([a, b])
        self.assertFalse(result.matches)
        self.assertEqual(result.words, b.words + a.words)
        self.assertEqual(result.reviews[0].suggested, "both")

    def test_isolated_disagreement_can_be_resolved_without_changing_neighbors(self):
        a = clip("a", 0, ("a", 1050, 1150), ("red", 1200, 1400), ("box", 1550, 1750))
        b = clip("b", 1000, ("A", 1050, 1150), ("blue", 1210, 1400), ("box.", 1550, 1750))
        clips = [a, b]
        (review,) = join(clips).reviews
        self.assertEqual((review.start_ms, review.end_ms), (1200, 1400))
        self.assertEqual(review.suggested, "left")
        for choice, expected in (("left", ["red"]), ("right", ["blue"]), ("both", ["red", "blue"])):
            result = join(clips, choices={review.id: choice})
            self.assertEqual(result.unresolved, 0)
            self.assertEqual([w.text for w in result.words], ["a", *expected, "box."])
        with self.assertRaises(ValueError):
            join(clips, choices={review.id: "guess"})
        with self.assertRaises(ValueError):
            join([a, clip("b", 1000, ("green", 1210, 1400))], choices={review.id: "right"})

    def test_one_token_cannot_merge_two_disjoint_events_across_three_windows(self):
        a = clip("a", 0, ("go", 1800, 2000))
        b = clip("b", 1000, ("go", 1900, 2100))
        c = clip("c", 2000, ("go", 2000, 2200))
        result = join([a, b, c])
        self.assertLessEqual(len(result.matches), 1)
        self.assertEqual(len(result.words), 2)

    def test_crossing_two_overlaps_generates_one_consistent_review(self):
        clips = [clip("a", 0), clip("b", 1000, ("go", 1900, 2100)), clip("c", 2000)]
        (item,) = join(clips).reviews
        empty = "right" if item.left else "left"
        resolved = join(clips, choices={item.id: empty})
        self.assertEqual((resolved.words, resolved.unresolved), ((), 0))

    def test_nonoverlapping_clips_are_not_deduplicated(self):
        a = clip("a", 0, ("go", 1800, 2000))
        b = clip("b", 2000, ("go", 2000, 2200))
        result = join([a, b])
        self.assertEqual(result.words, a.words + b.words)
        self.assertEqual(result.reviews, ())

    def test_reject_invalid_settings_gaps_and_excessive_overlap_size(self):
        a = clip("a", 0)
        for tolerance in (-1, True, 0.1):
            with self.assertRaises(ValueError):
                join([a], tolerance_ms=tolerance)
        for clips in ([], [a, clip("b", 2001)], [a, clip("b", 1000, *(("x", 1010, 1020),) * 513)]):
            with self.assertRaises(ValueError):
                join(clips)
