# 第三方项目与配图

ARM 自有代码采用 [GPLv3](LICENSE)（`GPL-3.0-only`）。本文件列出配图、外部程序与依赖的来源范围，便于维护者逐项核对。

## 默认配图

| 用途 | 仓库文件 |
| --- | --- |
| 桌宠收起、展开 | `assets/pet/pet_normal.png`、`assets/pet/pet_active.png` |
| 通知区域、桌面快捷方式 | `assets/tray/gold.png`、`tools/monitor.ico` |
| 气泡中的资源 | `assets/icons/` 下的 `oil.png`、`coin.png`、`ap.png`、`yellow.png`、`purple.png`、`pt.png` |
| 首页预览 | `docs/overview.png` 由 ARM 界面和模拟数据生成，包含上述部分配图 |

这些文件沿用项目既有配图。涉及《碧蓝航线》的美术、角色与标识等权利归各自权利人所有。ARM 的代码许可不对第三方素材另行授权。配图的原始作者信息及再分发许可尚未全部核实，发布或复用前请核实，必要时替换配图并同步更新预览。

## 外部程序与模型

- [ALAS](https://github.com/LmeSzinc/AzurLaneAutoScript) 提供可选的本地日志和海域数据来源。安装向导会在缺少对应资源图时尝试读取本机 ALAS 目录。ARM 不附带 ALAS、游戏、模拟器或 ADB。
- [AzurPilot 的 PP-OCRv6 模型目录](https://github.com/wess09/AzurPilot/tree/c8ddc0c6f06b55f054742f5deb782e45a4aec0ea/bin/ocr_models/ppocr-v6) 提供可选识别模型和字典。模型与字典单独获取，使用及再分发前请核对对应许可。安装方法见[安装与校准](docs/INSTALL.md)。

## 运行依赖

[requirements.txt](requirements.txt) 列出 PySide6-Essentials、Pillow、NumPy、ONNX Runtime 和 cryptography 的版本。源码包不附带这些库或 Python 运行环境。打包可执行程序时，请核对实际分发的依赖、许可文本和署名要求。

