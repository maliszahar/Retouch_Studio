"""Check dependencies, verified model files, and ONNX session loading (not inference)."""
import traceback, sys
try:
    import tkinter, numpy, PIL, onnxruntime
    from inference import session
    print('ONNX Runtime:',onnxruntime.__version__,'available:',onnxruntime.get_available_providers(),flush=True)
    for name in ('rfdetr-seg-medium.onnx','sam2.1_hiera_tiny_encoder.onnx','sam2.1_hiera_tiny_decoder.onnx'):
        print('Loading',name,flush=True)
        s=session(name)
        print('Inputs:', [(x.name,x.shape) for x in s.get_inputs()],flush=True)
        print('Outputs:', [(x.name,x.shape) for x in s.get_outputs()],flush=True)
        del s
    print('CPU sessions loaded. Inference not yet tested.',flush=True)
except Exception:
    traceback.print_exc();sys.exit(1)
