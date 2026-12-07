"""PDF 文档解析：确定性事实提取（页数 / 题号计数 / 文本摘录）。

分工原则「算法算、模型说」：本模块只提供可靠的事实，
难度判断与总耗时估算（语义工作）交给模型基于摘录完成。

限制与防御：
- 最多读 MAX_EXTRACT_PAGES 页、摘录头尾若干字符（控制上下文成本）；
- 扫描版 PDF 提取不到文本（chars=0），模型应据此如实告知用户；
- pypdf 对损坏文件可能抛异常，由调用方（工具层 execute_tool）兜底转错误 JSON。
"""
import re
from pathlib import Path

from pypdf import PdfReader

MAX_EXTRACT_PAGES = 30
HEAD_CHARS = 1500
TAIL_CHARS = 300

# 题号启发式：'1.' / '1、' / '(3)' / 'Problem 4' 等行首模式
_QUESTION_PATTERNS = [
    re.compile(r"^\d{1,2}[\.、．)\s]"),
    re.compile(r"^[（(]\d{1,2}[)）]"),
    re.compile(r"^(problem|question|q)\s*\d+", re.IGNORECASE),
]


def count_questions(text: str) -> int:
    """统计疑似题目行数量（启发式，仅供模型参考）。"""
    n = 0
    for line in text.splitlines():
        s = line.strip()
        if s and any(p.match(s) for p in _QUESTION_PATTERNS):
            n += 1
    return n


def extract_pdf_facts(path: str | Path) -> dict:
    reader = PdfReader(str(path))
    pages = len(reader.pages)
    texts: list[str] = []
    for page in reader.pages[:MAX_EXTRACT_PAGES]:
        try:
            texts.append(page.extract_text() or "")
        except Exception:
            texts.append("")  # 单页解析失败不影响整体
    # 只拼接非空页文本，避免空白页 join 出的孤立换行被算进 chars
    full = "\n".join(t.strip() for t in texts if t.strip())
    truncated = len(full) > HEAD_CHARS + TAIL_CHARS
    excerpt = full[:HEAD_CHARS]
    if truncated:
        excerpt += f"\n...（中间省略）...\n{full[-TAIL_CHARS:]}"
    return {
        "pages": pages,
        "pages_read": min(pages, MAX_EXTRACT_PAGES),
        "chars": len(full),
        "question_count": count_questions(full),
        "excerpt": excerpt.strip(),
        "truncated": truncated,
    }
