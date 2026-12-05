"""Build the current CCX and both update ZIPs, without photos/models/environments."""
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "Retouch_Studio"
ENGINE = APP / "local_engine"
VERSION = json.loads((ENGINE / "manifest.json").read_text())["version"]
CCX_FILES = ["manifest.json", "index.html", "main.js", "styles.css", "workflow_state.js",
             "workflow_panel.js", "collapsible_ui.js", "panel_lifecycle.js", "server.py", "people_worker.py",
             "people_workflow.py", "model_lifecycle.py", "sapiens_runtime.py", "sapiens_worker.py", "skin_mask.py", "lasso_preview.py", "lasso_motion.py", "lasso_transfer.py", "lasso_window.py", "mask_composition.py", "sam31_contact.py", "sam31_diagnostics.py", "sam31_boxes.py", "sam31_additions.py", "sam31_runtime.py", "sam31_worker.py", "sam31_model.py", "sam31_gpu_probe.py", "perf_trace.py", "perf_trace.js", "START_LOCAL_ENGINE.bat", "STOP_LOCAL_ENGINE.bat",
             "REGISTER_START_BUTTON.bat", "engine_control.ps1", "engine_start.ps1", "engine_connection.js", "register_engine.ps1"]
CCX_FILES += [p.relative_to(ENGINE).as_posix() for p in sorted((ENGINE / "icons").glob("*.png"))]
ENGINE_FILES = CCX_FILES + ["requirements.txt", "INSTALL_REQUIREMENTS.bat", "HOW_TO_UPDATE.txt", "CONFIGURE_SAM31.bat", "configure_sam31.ps1", "CONFIGURE_SKIN_MODELS.bat", "configure_skin_models.ps1"]

def add(archive, name, data):
    # Fixed metadata makes a repeated build byte-for-byte reproducible.
    info = zipfile.ZipInfo(name, (2026, 12, 3, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o100644 << 16
    archive.writestr(info, data)

ccx = APP / f"Retouch_Studio_{VERSION}.ccx"
with zipfile.ZipFile(ccx, "w") as archive:
    for name in sorted(CCX_FILES):
        add(archive, name, (ENGINE / name).read_bytes())
# Older CCX and ZIP files stay untouched; only the new CCX is in this update.
notes = (APP / f"ЗМІНИ_{VERSION}_uk.md").read_bytes()
package = ROOT / f"Retouch_Studio_{VERSION}.zip"
with zipfile.ZipFile(package, "w") as archive:
    for name in sorted(ENGINE_FILES):
        add(archive, "local_engine/" + name, (ENGINE / name).read_bytes())
    # Replace the obsolete root BATs too: users must not accidentally re-enable
    # the old Windows-login launcher by running a leftover root registrar.
    for name in ("REGISTER_START_BUTTON.bat", "START_LOCAL_ENGINE.bat", "STOP_LOCAL_ENGINE.bat"):
        add(archive, name, (APP / name).read_bytes())
    add(archive, ccx.name, ccx.read_bytes())
    add(archive, "ПРОЧИТАЙТЕ_МЕНЕ.txt", notes)
    add(archive, f"TESTING_{VERSION}_uk.md", (APP / f"TESTING_{VERSION}_uk.md").read_bytes())
full = ROOT / f"Retouch_Studio_{VERSION}_full.zip"
full.write_bytes(package.read_bytes())
for path in (ccx, package, full):
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None
    print(path.relative_to(ROOT), path.stat().st_size)
