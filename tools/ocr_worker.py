"""常驻 OCR 工作进程（用 ALAS 自带 toolkit python 运行，复用其 azur_lane 数字模型）。

用法:
  <ALAS Python> tools\\ocr_worker.py

协议（stdin）: <crop.png 路径>\\t<结果输出路径>
  收到一行后：用 ALAS 的 extract_letters 做金色掩码 → 数字模型识别 → 结果写入输出文件。
  结果走文件，不受 ALAS 日志污染影响。
"""
import os
import sys

from pathlib import Path
ALAS = str(Path(sys.executable).resolve().parents[1])
if not (Path(ALAS)/"module/ocr").is_dir():
    raise SystemExit("Use the Python executable from ALAS/toolkit")
os.chdir(ALAS)
sys.path.insert(0, ALAS)

import types                                 # noqa: E402

import numpy as np                          # noqa: E402
from PIL import Image                       # noqa: E402

# 用假 logger 顶掉 ALAS 的日志（它会写 ./log/xxx.txt，可能因权限/占用失败）
_fake = types.ModuleType("module.logger")


class _NullLogger:
    def __getattr__(self, _name):
        def _noop(*_a, **_kw):
            return None
        return _noop


_fake.logger = _NullLogger()
sys.modules["module.logger"] = _fake

from module.base.utils import extract_letters   # noqa: E402
from module.ocr.models import OcrModel          # noqa: E402

ALPHABET = "0123456789"
LETTER = (255, 210, 74)     # 默认按活动 PT 的金色
THRESHOLD = 100


def parse_letter(spec: str):
    try:
        parts = [int(x) for x in spec.split(",")[:3]]
        if len(parts) == 3:
            return tuple(parts)
    except Exception:
        pass
    return LETTER


def main() -> None:
    ocr = OcrModel().azur_lane
    print("READY", flush=True)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        fields = line.split("\t")
        if len(fields) < 2:
            continue
        crop_path, out_path = fields[0], fields[1]
        letter = parse_letter(fields[2]) if len(fields) > 2 and fields[2] else LETTER
        try:
            arr = np.asarray(Image.open(crop_path).convert("RGB"))
            masked = extract_letters(arr, letter=letter, threshold=THRESHOLD)
            res = ocr.atomic_ocr_for_single_lines([masked], ALPHABET)
            text = "".join(res[0]) if res else ""
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(text)
        except Exception as e:  # noqa: BLE001
            with open(out_path, "w", encoding="utf-8") as f:
                f.write("ERR:" + str(e)[:200])


if __name__ == "__main__":
    main()
