# 理笺 LiJian

面向科研工作者的本地轻量级论文整理工具：自动识别 PDF 论文标题，一键重命名并建夹归档，支持事务化撤回。

## 运行

```bash
pip install -r requirements.txt
python main.py
```

## 功能

- **四级标题识别流水线**：DOI/arXiv 标识符溯源（Crossref / arXiv API，3 秒超时优雅降级）→ PyMuPDF 版面视觉启发式 → 元数据清洗 → 可选大模型兜底（设置中开启）。
- **两种执行模式**：仅重命名 / 建夹归档（`标题/标题.pdf`，移动而非复制）。
- **冲突防护**：目标已存在时标记冲突，支持跳过或追加编号 `(2)`；导入时基于 SHA-256 去重。
- **一键撤回**：SQLite 事务日志，按批次精确还原文件位置并清理空文件夹。
- **拖拽导入**：Windows WebView2 下通过 pywebview 原生 DOM drop 事件获取真实绝对路径，另有点击选取作为可靠入口。

## 测试

```bash
pip install pytest
python -m pytest tests/
```

## 打包为单文件 exe

```bash
pip install pyinstaller
pyinstaller --noconsole --onefile --name LiJian --add-data "ui;ui" main.py
```

产物位于 `dist/LiJian.exe`，运行后会在 exe 同级生成 `data/` 目录存放配置与历史。
