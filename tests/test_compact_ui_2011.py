"""Лише структура компактних меню 2.0.12; без Photoshop і моделей."""
from html.parser import HTMLParser
from pathlib import Path
import unittest

ENGINE = Path(__file__).resolve().parents[1] / "Retouch_Studio/local_engine"
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}


class Structure(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.stack, self.elements, self.ids = [], [], {}
        self.feed(text)
        if self.stack:
            raise AssertionError(f"Unclosed elements: {self.stack}")

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        element = {"tag": tag, "attrs": attrs, "ancestors": [item[1] for item in self.stack]}
        self.elements.append(element)
        if attrs.get("id"):
            if attrs["id"] in self.ids:
                raise AssertionError(f"Duplicate ID: {attrs['id']}")
            self.ids[attrs["id"]] = element
        if tag not in VOID:
            self.stack.append((tag, attrs.get("id")))

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1][0] != tag:
            raise AssertionError(f"Mismatched closing tag: {tag}; stack={self.stack}")
        self.stack.pop()


class CompactUITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ui = Structure((ENGINE / "index.html").read_text())

    def test_retouch_closed_and_contains_every_slider_and_zone_checkbox(self):
        group = self.ui.ids["retouchSettings"]
        self.assertEqual(group["tag"], "section")
        self.assertNotIn("open", group["attrs"])
        sliders = [e for e in self.ui.elements if e["tag"] == "input" and e["attrs"].get("type") == "range"]
        self.assertGreaterEqual(len(sliders), 15)
        for slider in sliders:
            if slider["attrs"].get("id") == "workflowClickTolerance":
                self.assertIn("workflowClickTools", slider["ancestors"])
                continue
            self.assertIn("retouchSettings", slider["ancestors"])
        for name in ["skinAllOn", "faceOn", "neckOn", "handsOn", "legsOn"]:
            self.assertIn("retouchSettings", self.ui.ids[name]["ancestors"])
            self.assertIn("retouchZones", self.ui.ids[name]["ancestors"])
        self.assertEqual(self.ui.ids["retouchZones"]["tag"], "section")

    def test_fallback_closed_without_hiding_required_profile_or_bottom_actions(self):
        group = self.ui.ids["workflowAdvanced"]
        self.assertEqual(group["tag"], "section")
        self.assertNotIn("open", group["attrs"])
        for name in ["workflowPeople", "workflowMove", "workflowLogButton", "workflowSelectionDebug"]:
            self.assertIn("workflowAdvanced", self.ui.ids[name]["ancestors"])
        for name in ["subjectGroup", "subjectSelect", "workflowSeparate", "workflowConfirm", "cutoutLayerButton"]:
            self.assertNotIn("workflowAdvanced", self.ui.ids[name]["ancestors"])
            self.assertNotIn("retouchSettings", self.ui.ids[name]["ancestors"])

    def test_explicit_toggle_body_for_every_group(self):
        self.assertFalse(any(e["tag"] in {"details", "summary"} for e in self.ui.elements))
        buttons = [e for e in self.ui.elements if "data-collapse-target" in e["attrs"]]
        self.assertEqual(len(buttons), 7)
        for button in buttons:
            self.assertEqual(button["tag"], "button")
            body = self.ui.ids[button["attrs"]["data-collapse-target"]]
            opened = button["attrs"]["aria-expanded"] == "true"
            self.assertEqual(body["attrs"]["style"], "display:block" if opened else "display:none")
        for name in ["workflowAdvanced", "retouchSettings"]:
            button = next(e for e in buttons if name in e["ancestors"])
            self.assertEqual(button["attrs"]["aria-expanded"], "false")

    def test_original_default_values_kept(self):
        inputs = {e["attrs"].get("data-output"): e["attrs"] for e in self.ui.elements if e["tag"] == "input"}
        self.assertEqual(inputs["smoothingOut"]["value"], "35")
        self.assertEqual(inputs["textureOut"]["value"], "90")
        self.assertEqual(inputs["molesOut"]["value"], "0")
        self.assertIn("disabled", self.ui.ids["skinAllOn"]["attrs"])
        self.assertIn("checked", self.ui.ids["faceOn"]["attrs"])


if __name__ == "__main__":
    unittest.main()
