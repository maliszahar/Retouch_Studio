"""Retouch Studio 2.0.25: a real, tiny Triton launch (not torch.compile)."""
import torch
import triton
import triton.language as tl


@triton.jit
def _add_one(source, target, n: tl.constexpr, block: tl.constexpr):
    offsets = tl.program_id(0) * block + tl.arange(0, block)
    values = tl.load(source + offsets, offsets < n, other=0)
    tl.store(target + offsets, values + 1, offsets < n)


def run():
    source = torch.arange(1024, dtype=torch.float32, device="cuda")
    target = torch.empty_like(source)
    _add_one[(4,)](source, target, 1024, 256)
    torch.cuda.synchronize()
    torch.testing.assert_close(target, source + 1)
    return {"triton": triton.__version__, "kernel_executed": True}
