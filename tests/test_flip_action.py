import unittest

from actions.flip_action import flip_selected_text


class FlipActionTests(unittest.TestCase):
    def test_english_to_hebrew(self):
        self.assertEqual(flip_selected_text("dsr"), "גדר")
        self.assertEqual(flip_selected_text("tbh"), "אני")

    def test_round_trip(self):
        original = "hello world"
        self.assertEqual(flip_selected_text(flip_selected_text(original)), original)


if __name__ == "__main__":
    unittest.main()
