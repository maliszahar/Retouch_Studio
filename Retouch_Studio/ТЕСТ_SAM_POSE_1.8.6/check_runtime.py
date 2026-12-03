"""Standalone preflight: imports, source integrity and strict checkpoint loading."""
import sys
from setup_model import SOURCE_DIR, MODEL_PATH, WEIGHT_SIZE, WEIGHT_SHA, source_ok, sha256

if not source_ok(SOURCE_DIR): raise RuntimeError('SAM source missing or damaged')
if not MODEL_PATH.is_file() or MODEL_PATH.stat().st_size != WEIGHT_SIZE or sha256(MODEL_PATH) != WEIGHT_SHA:
    raise RuntimeError('SAM model missing or hash mismatch')
sys.path.insert(0, str(SOURCE_DIR))
import cv2, numpy, torch, tkinter, scipy, iopath
from bboxmaskpose.sam2.build_sam import build_sam2
from bboxmaskpose.sam2.sam2_image_predictor import SAM2ImagePredictor
config = SOURCE_DIR / 'bboxmaskpose' / 'sam2' / 'configs' / 'sam-pose2seg' / 'sam-pose2seg_hiera_b+.yaml'
print('Checking that model weights load (CPU)...', flush=True)
model = build_sam2(str(config), ckpt_path=str(MODEL_PATH), device='cpu', apply_postprocessing=True)
SAM2ImagePredictor(model, max_hole_area=0, max_sprinkle_area=0)
print('SAM-pose2seg model load preflight OK (inference has not run).', flush=True)
