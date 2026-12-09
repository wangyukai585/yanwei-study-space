#!/bin/bash
# 把 docs/ 下的 Markdown 文档导出为 Word（需要安装 pandoc），再调整为中文排版。
# 用法：bash scripts/build_docs.sh
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/docs" || exit 1
mkdir -p word
for name in 软件需求规约 软件设计模型 测试报告 人机协作开发经验报告; do
  pandoc "$name.md" -o "word/研位_${name}.docx" \
    --from markdown+east_asian_line_breaks \
    --toc --toc-depth=2 -M toc-title=目录 \
    --lua-filter "$ROOT/scripts/image_width.lua"
  "$ROOT/.venv/bin/python" "$ROOT/scripts/polish_docx.py" "word/研位_${name}.docx"
done
