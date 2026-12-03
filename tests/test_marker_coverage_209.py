"""Перевірка лише сітки зайнятості 2.0.9, без ваг моделей і приватних фото."""
import ast
from pathlib import Path
import unittest

import numpy as np

source = Path(__file__).resolve().parents[1] / "Retouch_Studio/local_engine/people_worker.py"
tree = ast.parse(source.read_text())
function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "mask_coverage")
namespace = {"np": np}
exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), "exec"), namespace)
mask_coverage = namespace["mask_coverage"]


class CoverageTest(unittest.TestCase):
    def test_every_cell_covers_its_exact_source_region(self):
        for height, width in [(1, 1), (13, 7), (101, 197), (311, 509)]:
            rng = np.random.default_rng(209)
            mask = (rng.random((height, width)) < .005).astype(np.uint8)
            # Навіть один піксель з мінімальною alpha на краю не має загубитися.
            mask[0, 0] = 1
            mask[-1, -1] = 1
            grid = mask_coverage(mask)
            for y in range(grid["rows"]):
                y0, y1 = y * height // grid["rows"], (y + 1) * height // grid["rows"]
                for x in range(grid["cols"]):
                    x0, x1 = x * width // grid["cols"], (x + 1) * width // grid["cols"]
                    self.assertEqual(grid["cells"][y][x] == "1", bool(mask[y0:y1, x0:x1].any()))

    def test_empty_mask(self):
        grid = mask_coverage(np.zeros((101, 197), np.uint8))
        self.assertFalse(any("1" in row for row in grid["cells"]))


if __name__ == "__main__":
    unittest.main()
