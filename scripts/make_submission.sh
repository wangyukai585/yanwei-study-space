#!/bin/bash
# 生成课程提交用的压缩包：四份 Word 文档 + 源代码。
# 修改文档后先运行 bash scripts/build_docs.sh，再运行本脚本。
# 用法：bash scripts/make_submission.sh    输出：上一级目录的 研位_大作业提交.zip
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/../研位_大作业提交"
rm -rf "$OUT" "$OUT.zip"
mkdir -p "$OUT/4_软件代码"
cp "$ROOT/docs/word/研位_软件需求规约.docx" "$OUT/1_研位_软件需求规约_V2.0.docx"
cp "$ROOT/docs/word/研位_软件设计模型.docx" "$OUT/2_研位_软件设计模型_V2.0.docx"
cp "$ROOT/docs/word/研位_测试报告.docx" "$OUT/3_研位_测试报告.docx"
cp "$ROOT/docs/word/研位_人机协作开发经验报告.docx" "$OUT/5_研位_人机协作开发经验报告.docx"
# git archive 只导出已提交的文件，不含虚拟环境和数据库。
git -C "$ROOT" archive HEAD | tar -x -C "$OUT/4_软件代码"
(cd "$OUT/.." && zip -qr "研位_大作业提交.zip" "研位_大作业提交")
rm -rf "$OUT"
echo "已生成 $(cd "$ROOT/.." && pwd)/研位_大作业提交.zip"
