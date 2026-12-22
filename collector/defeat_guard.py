"""Identification only. White lettering shapes must match both reference regions."""
from pathlib import Path
from functools import lru_cache
from PIL import Image
import numpy as np

REGIONS=((229,218,567,299),(159,614,489,648))
def mask(im,box):
    pixels=np.asarray(im.crop(box).convert("RGB"))
    return pixels.min(axis=2)>=205

@lru_cache(maxsize=1)
def templates():
    path=Path(__file__).resolve().parents[1]/'sources'/'defeat_sample.png'
    with Image.open(path) as ref:
        if ref.size!=(1280,720):raise ValueError("reference size")
        result=[mask(ref,box) for box in REGIONS]
        if any(not .015<r.mean()<.60 for r in result):raise ValueError("reference invalid")
        return result

def is_defeat(im):
    if im is None or im.size!=(1280,720):return False
    try:
        for box,ref in zip(REGIONS,templates()):
            observed=mask(im,box)
            iou=(observed & ref).sum()/max(1,(observed | ref).sum())
            if iou<.76:return False
        return True
    except (ValueError,OSError,TypeError):return False

