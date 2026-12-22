"""PP-OCRv6 识别（只做识别，不做检测）—— 移植自 AzurPilot 的模型。

模型来自 AzurPilot 的 bin/ocr_models/ppocr-v6/：
  PP-OCRv6_tiny_rec.onnx / PP-OCRv6_small_rec.onnx / PP-OCRv6_medium_rec.onnx
  ppocrv6_tiny_dict.txt / ppocrv6_dict.txt
只依赖 onnxruntime，不需要 rapidocr 那一堆包。
"""
from pathlib import Path
from collections import OrderedDict
from hashlib import blake2b
from threading import Lock
from typing import List, Optional, Tuple

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
MODEL_DIR = ROOT / "assets" / "ppocr"
H = 48                     # PP-OCR 识别固定输入高度
MAX_W = 480


# 三档模型：名字 -> (模型文件, 字典文件)
MODELS = {
    "tiny": ("PP-OCRv6_tiny_rec.onnx", "ppocrv6_tiny_dict.txt"),
    "small": ("PP-OCRv6_small_rec.onnx", "ppocrv6_dict.txt"),
    "medium": ("PP-OCRv6_medium_rec.onnx", "ppocrv6_dict.txt"),
}
# 精度优先：有大的就用大的
PRECISION_ORDER = ("medium", "small", "tiny")


def best_available() -> str:
    try:
        choice = (ROOT / 'data/ocr-profile.txt').read_text('ascii').strip()
    except (OSError, UnicodeError):
        choice = ''
    order = (choice, *PRECISION_ORDER) if choice in MODELS else PRECISION_ORDER
    for size in order:
        m, d = MODELS[size]
        if (MODEL_DIR / m).exists() and (MODEL_DIR / d).exists():
            return size
    return "tiny"


class PPOCR:
    def __init__(self, model: Optional[Path] = None, dict_path: Optional[Path] = None) -> None:
        self.session = None
        self._results = OrderedDict()
        self._lock = Lock()
        self.charset: List[str] = []
        if model is None:
            size = best_available()
            m_name, d_name = MODELS[size]
            model = MODEL_DIR / m_name
            dict_path = dict_path or (MODEL_DIR / d_name)
        if not model.exists() or not dict_path.exists():
            return
        try:
            import onnxruntime as ort
            so = ort.SessionOptions()
            # Very narrow number crops. A large thread pool costs more than inference.
            so.intra_op_num_threads = 2
            so.inter_op_num_threads = 1
            so.add_session_config_entry("session.intra_op.allow_spinning", "0")
            so.add_session_config_entry("session.inter_op.allow_spinning", "0")
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            self.session = ort.InferenceSession(str(model), so, providers=["CPUExecutionProvider"])
            self.input_name = self.session.get_inputs()[0].name
            self.charset = ["blank"] + [l.strip("\n") for l in
                                        dict_path.read_text(encoding="utf-8").splitlines()] + [" "]
        except Exception:
            self.session = None

    @property
    def ok(self) -> bool:
        return self.session is not None

    def _prep(self, img: Image.Image) -> np.ndarray:
        im = img.convert("RGB")
        w, h = im.size
        nw = max(1, min(MAX_W, round(w * H / h)))
        im = im.resize((nw, H), Image.BILINEAR)
        a = np.asarray(im).astype(np.float32) / 255.0
        a = (a - 0.5) / 0.5
        a = a.transpose(2, 0, 1)[None, :, :, :]      # (1,3,H,W)
        return a

    def clear_cache(self):
        with self._lock:
            self._results.clear()

    def read(self, img: Image.Image) -> Tuple[str, float]:
        """返回 (文本, 平均置信度)。"""
        if not self.ok:
            return "", 0.0
        # Cache only model output for identical RGB pixels, never observations,
        # timestamps or votes. Keep hashes, not screenshots. No disk cache.
        rgb = img if img.mode == "RGB" else img.convert("RGB")
        key = (rgb.size, blake2b(rgb.tobytes(), digest_size=20).digest())
        with self._lock:
            if key in self._results:
                self._results.move_to_end(key)
                return self._results[key]
        x = self._prep(rgb)
        try:
            out = self.session.run(None, {self.input_name: x})[0]
        except Exception:
            return "", 0.0
        # out: (1, T, C)
        logits = out[0]
        idx = logits.argmax(axis=1)
        prob = logits[np.arange(len(idx)), idx]
        chars, confs = [], []
        prev = -1
        for i, k in enumerate(idx):
            if k != prev and k != 0:
                if k < len(self.charset):
                    chars.append(self.charset[k])
                    confs.append(float(prob[i]))
            prev = k
        result = ("".join(chars), sum(confs) / len(confs)) if chars else ("", 0.0)
        with self._lock:
            self._results[key] = result
            if len(self._results) > 64:
                self._results.popitem(last=False)
        return result


_inst: Optional[PPOCR] = None
_CACHE: dict = {}


def get(size: str = "") -> PPOCR:
    """取识别器实例。size 不填 = 用可用的最高精度档。"""
    global _inst
    if not size:
        if _inst is None:
            _inst = PPOCR()
        return _inst
    if size not in _CACHE:
        m_name, d_name = MODELS[size]
        _CACHE[size] = PPOCR(MODEL_DIR / m_name, MODEL_DIR / d_name)
    return _CACHE[size]
