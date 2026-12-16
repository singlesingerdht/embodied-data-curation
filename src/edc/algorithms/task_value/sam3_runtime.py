"""价值算法共用的 SAM3 加载和推理环境：让 SAM3 能在没有 GPU 的机器上跑。

SAM3 源码里有几处写死 device="cuda"（建模型时预算的位置编码、坐标缓存，往 GPU 拷数据前的锁页内存等），
没有 GPU 时直接报错；它的 MLP 又写死按 bf16 算。这里不改 SAM3 安装包，只在加载和推理时套一层上下文。
"""
from contextlib import contextmanager, nullcontext


def on_cpu(torch):
    """上下文：把所有指向 cuda 的张量创建和 .to/.cuda/.pin_memory 都改到 CPU。"""
    from torch.overrides import TorchFunctionMode

    def cuda(device):
        return (isinstance(device, str) and device.startswith("cuda")) or (
            isinstance(device, torch.device) and device.type == "cuda")

    class CudaToCpu(TorchFunctionMode):
        def __torch_function__(self, func, types, args=(), kwargs=None):
            kwargs = dict(kwargs or {})
            if cuda(kwargs.get("device")):
                kwargs["device"] = "cpu"
            if func in (torch.Tensor.cuda, torch.Tensor.pin_memory):  # 锁页内存只给往 GPU 拷数据用
                return args[0]
            if func is torch.Tensor.to:
                args = tuple("cpu" if cuda(a) else a for a in args)
            return func(*args, **kwargs)

    return CudaToCpu()


def loading(torch, device):
    """建模型时用的上下文。"""
    return on_cpu(torch) if device == "cpu" else nullcontext()


@contextmanager
def inference(torch, device):
    """推理时用的上下文：不记梯度、bf16 自动混合精度（CPU 上也要开，否则 SAM3 的 bf16 MLP 和 float32 权重对不上）。"""
    with torch.inference_mode(), torch.autocast(device_type=device, dtype=torch.bfloat16), loading(torch, device):
        yield
