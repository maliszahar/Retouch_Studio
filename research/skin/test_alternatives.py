"""Isolated research tests; not added to the application's runtime or package."""
from pathlib import Path
import sys
import unittest
import tempfile
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare_alternatives as compare


class AlternativeContracts(unittest.TestCase):
    def test_rgb_normalization_from_embedded_metadata_not_third_party_readme(self):
        rgb = np.zeros((7, 11, 3), np.uint8)
        rgb[:] = [255, 128, 0]
        before = rgb.copy()
        data = compare.prepare(rgb)
        self.assertEqual(data.dtype, np.float32)
        self.assertEqual(data.shape, (1, 256, 256, 3))
        np.testing.assert_allclose(data[0, 0, 0], [1, 128 / 127.5 - 1, -1], atol=1e-7)
        self.assertTrue(np.array_equal(rgb, before))

    def test_softmax_skin_is_sum_of_channels_two_and_three(self):
        logits = np.zeros((1, 256, 256, 6), np.float32)
        score = compare.skin_probability(logits)
        np.testing.assert_allclose(score, 1 / 3, rtol=1e-6)
        logits[:, :, :, 2:4] = 5
        self.assertTrue((compare.skin_probability(logits) > .98).all())

    def test_hair_and_clothes_are_not_skin(self):
        logits = np.zeros((1, 256, 256, 6), np.float32)
        logits[:, :, :, 1] = 10
        logits[:, :, :, 4] = 10
        self.assertFalse((compare.skin_probability(logits) > .5).any())

    def test_softmax_is_stable_for_large_logits(self):
        logits = np.full((1, 256, 256, 6), 10000, np.float32)
        np.testing.assert_allclose(compare.skin_probability(logits), 1 / 3, rtol=1e-6)

    def test_bad_shape_and_non_finite_scores_rejected(self):
        with self.assertRaises(ValueError): compare.skin_probability(np.zeros((1, 1)))
        logits = np.full((1, 256, 256, 6), np.nan, np.float32)
        with self.assertRaises(ValueError): compare.skin_probability(logits)

    def test_exact_confusion_counts_and_empty_denominators(self):
        result = compare.metrics(np.array([[255, 0], [255, 0]]), np.array([[1, 1], [0, 0]]))
        self.assertEqual((result['tp'], result['fp'], result['fn']), (1, 1, 1))
        self.assertAlmostEqual(result['iou'], 1 / 3)
        self.assertIsNone(compare.metrics(np.zeros((1, 1)), np.zeros((1, 1)))['recall'])
        with self.assertRaises(ValueError): compare.metrics(np.zeros((1, 1)), np.zeros((2, 1)))

    def test_lfs_pointer_is_not_a_model_and_is_not_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'model.tflite'
            pointer = b'version https://git-lfs.github.com/spec/v1\n'
            path.write_bytes(pointer)
            with self.assertRaises(ValueError): compare.verify_model(path)
            self.assertEqual(path.read_bytes(), pointer)

    def test_research_roundoff_tolerance_does_not_hide_invalid_predictions(self):
        scores = np.zeros((1, 3, 512, 512), np.float32)
        scores[0, 0, 0, 0] = np.nextafter(np.float32(1), np.float32(2))
        clipped = compare.roundoff_only(scores)
        self.assertEqual(float(clipped.max()), 1)
        self.assertTrue(np.array_equal(scores > .5, clipped > .5))
        scores[0, 0, 0, 0] = 1.01
        with self.assertRaises(ValueError): compare.roundoff_only(scores)

    def test_real_cached_model_metadata_if_present(self):
        path = compare.ROOT / '.cache/skin_review/alternatives/selfie_multiclass_256x256.tflite'
        if not path.is_file(): self.skipTest('optional external cache absent')
        data = compare.verify_model(path)
        result = compare.assert_metadata(path, data)
        self.assertEqual(result, {'mean': [127.5], 'std': [127.5], 'activation': 'softmax', 'skin_channels': [2, 3]})


if __name__ == '__main__':
    unittest.main()
