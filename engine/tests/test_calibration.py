import math
import sys
import types
import unittest
from unittest.mock import patch

from engine.calibration import CountingLine, InsideSide, calibrate_frame


class FakeFrame:
    shape = (101, 201, 3)

    def copy(self):
        return self


class CountingLineTests(unittest.TestCase):
    def test_calibrate_frame_records_clicks_side_and_cleanup(self) -> None:
        fake_cv2 = types.ModuleType("cv2")
        fake_cv2.EVENT_LBUTTONDOWN = 1
        fake_cv2.FONT_HERSHEY_SIMPLEX = 0
        callback = None
        wait_count = 0
        destroyed_windows = []

        def set_mouse_callback(window_name, mouse_callback):
            nonlocal callback
            callback = mouse_callback

        def wait_key(delay):
            nonlocal wait_count
            del delay
            wait_count += 1
            if wait_count == 1:
                callback(fake_cv2.EVENT_LBUTTONDOWN, 50, 20, 0, None)
                callback(fake_cv2.EVENT_LBUTTONDOWN, 150, 80, 0, None)
                return -1
            return ord("r")

        fake_cv2.namedWindow = lambda name: None
        fake_cv2.setMouseCallback = set_mouse_callback
        fake_cv2.putText = lambda *args, **kwargs: None
        fake_cv2.circle = lambda *args, **kwargs: None
        fake_cv2.arrowedLine = lambda *args, **kwargs: None
        fake_cv2.imshow = lambda *args, **kwargs: None
        fake_cv2.waitKey = wait_key
        fake_cv2.destroyWindow = destroyed_windows.append

        with patch.dict(sys.modules, {"cv2": fake_cv2}):
            line = calibrate_frame(FakeFrame(), window_name="test calibration")

        self.assertEqual(
            line,
            CountingLine((0.25, 0.2), (0.75, 0.8), InsideSide.RIGHT),
        )
        self.assertEqual(destroyed_windows, ["test calibration"])

    def test_config_round_trip(self) -> None:
        line = CountingLine((0.25, 0.2), (0.75, 0.8), InsideSide.RIGHT)

        config = line.to_config()

        self.assertEqual(
            config,
            {
                "line": [[0.25, 0.2], [0.75, 0.8]],
                "inside": "right",
            },
        )
        self.assertEqual(CountingLine.from_config(config), line)

    def test_rejects_malformed_config(self) -> None:
        malformed_configs = (
            None,
            {},
            {"line": [[0.1, 0.2], [0.8, 0.9]]},
            {"inside": "left"},
            {"line": [[0.1, 0.2]], "inside": "left"},
            {"line": "not-points", "inside": "left"},
            {"line": [1, 2], "inside": "left"},
            {"line": [[-0.1, 0.2], [0.8, 0.9]], "inside": "left"},
            {"line": [[0.1, 0.2], [0.8, 0.9]], "inside": "centre"},
        )

        for config in malformed_configs:
            with self.subTest(config=config), self.assertRaises(ValueError):
                CountingLine.from_config(config)

    def test_scales_to_multiple_resolutions(self) -> None:
        line = CountingLine((0.25, 0.2), (0.75, 0.8), InsideSide.LEFT)

        for width, height in ((320, 240), (640, 480), (1280, 720), (1024, 768)):
            with self.subTest(width=width, height=height):
                start, end = line.to_pixels(width, height)
                self.assertEqual(start, (round(0.25 * (width - 1)), round(0.2 * (height - 1))))
                self.assertEqual(end, (round(0.75 * (width - 1)), round(0.8 * (height - 1))))

    def test_pixel_round_trip_is_within_one_pixel(self) -> None:
        for width, height in ((320, 240), (640, 480), (1280, 720), (1024, 768)):
            with self.subTest(width=width, height=height):
                original_start = (37, 41)
                original_end = (width - 24, height - 17)
                line = CountingLine.from_pixels(
                    original_start,
                    original_end,
                    width,
                    height,
                    "right",
                )
                converted_start, converted_end = line.to_pixels(width, height)
                for actual, expected in zip(converted_start + converted_end, original_start + original_end):
                    self.assertLessEqual(abs(actual - expected), 1)

    def test_classifies_visual_left_and_right(self) -> None:
        line = CountingLine((0.1, 0.5), (0.9, 0.5), InsideSide.LEFT)

        self.assertEqual(line.side_of((0.5, 0.25)), InsideSide.LEFT)
        self.assertEqual(line.side_of((0.5, 0.75)), InsideSide.RIGHT)
        self.assertIsNone(line.side_of((0.5, 0.5)))
        self.assertTrue(line.is_inside((0.5, 0.25)))
        self.assertFalse(line.is_inside((0.5, 0.75)))
        self.assertFalse(line.is_inside((0.5, 0.5)))

    def test_endpoint_order_controls_side_direction(self) -> None:
        forward = CountingLine((0.1, 0.5), (0.9, 0.5), InsideSide.LEFT)
        reverse = CountingLine((0.9, 0.5), (0.1, 0.5), InsideSide.LEFT)

        self.assertEqual(forward.side_of((0.5, 0.25)), InsideSide.LEFT)
        self.assertEqual(reverse.side_of((0.5, 0.25)), InsideSide.RIGHT)

    def test_tolerance_treats_nearby_point_as_on_line(self) -> None:
        line = CountingLine((0.0, 0.5), (1.0, 0.5), InsideSide.LEFT)

        self.assertIsNone(line.side_of((0.5, 0.4999), tolerance=0.001))
        self.assertEqual(line.side_of((0.5, 0.4999), tolerance=0.00001), InsideSide.LEFT)

    def test_rejects_invalid_normalized_points(self) -> None:
        invalid_points = ((-0.1, 0.5), (1.1, 0.5), (math.inf, 0.5), (0.5,))

        for point in invalid_points:
            with self.subTest(point=point), self.assertRaises(ValueError):
                CountingLine(point, (0.8, 0.8), InsideSide.LEFT)

    def test_rejects_identical_points(self) -> None:
        with self.assertRaisesRegex(ValueError, "distinct"):
            CountingLine((0.5, 0.5), (0.5, 0.5), InsideSide.LEFT)

    def test_rejects_invalid_inside_side(self) -> None:
        with self.assertRaisesRegex(ValueError, "left.*right"):
            CountingLine((0.1, 0.1), (0.9, 0.9), "centre")

    def test_rejects_invalid_frame_dimensions(self) -> None:
        line = CountingLine((0.1, 0.1), (0.9, 0.9), InsideSide.LEFT)

        for width, height in ((0, 480), (640, 1), (-1, 10)):
            with self.subTest(width=width, height=height), self.assertRaises(ValueError):
                line.to_pixels(width, height)

    def test_rejects_pixels_outside_frame(self) -> None:
        with self.assertRaisesRegex(ValueError, "inside the frame"):
            CountingLine.from_pixels((640, 10), (20, 20), 640, 480, InsideSide.LEFT)

    def test_rejects_invalid_tolerance(self) -> None:
        line = CountingLine((0.1, 0.1), (0.9, 0.9), InsideSide.LEFT)

        for tolerance in (-1.0, math.inf):
            with self.subTest(tolerance=tolerance), self.assertRaises(ValueError):
                line.side_of((0.5, 0.2), tolerance)


if __name__ == "__main__":
    unittest.main()
