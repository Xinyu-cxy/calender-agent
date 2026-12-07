"""生成演示用作业 PDF（英文文本，避免中文字体嵌入问题；用于阶段 7 多模态体验）。

用法（在 backend/ 目录）：
    .venv/Scripts/python scripts/make_sample_pdf.py

输出：backend/data/samples/assignment.pdf（2 页、8 道题，含截止时间提示）
在前端 Copilot 点 📎 上传后说「12月14日前完成，帮我规划」即可体验 DDL 学习规划。
"""
import sys
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

from fpdf import FPDF  # noqa: E402
from fpdf.enums import XPos, YPos  # noqa: E402


def _line(pdf: FPDF, h: float, text: str) -> None:
    """multi_cell 后光标回到左边距并换行（fpdf2 默认停在行尾右侧，必须显式指定）。"""
    pdf.multi_cell(0, h, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def make_assignment(path: Path) -> None:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    _line(pdf, 10, "Data Structures Assignment 3")
    pdf.set_font("Helvetica", "", 11)
    _line(pdf, 7, "Course: CS201 Data Structures    Due: Dec 14, 2026")
    _line(pdf, 7, "Instructions: Answer ALL questions. Show your work clearly.")
    pdf.ln(4)
    part_a = [
        "1. Analyze the time complexity of the given recursive function and prove it.",
        "2. Implement a binary search tree supporting insert, delete and in-order traversal.",
        "3. Prove that the height of an AVL tree with n nodes is O(log n).",
        "4. Compare adjacency matrix vs adjacency list for sparse graphs; justify.",
    ]
    for p in part_a:
        _line(pdf, 7, p)
        pdf.ln(2)

    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    _line(pdf, 9, "Part B")
    pdf.set_font("Helvetica", "", 11)
    part_b = [
        "5. Write Dijkstra's algorithm and trace it on the provided weighted graph.",
        "6. Build the Huffman tree for the given frequencies; compute average code length.",
        "7. Sort the sample array with quicksort; show every partition step.",
        "8. Design a hash table with chaining; analyze the expected cost of search.",
    ]
    for p in part_b:
        _line(pdf, 7, p)
        pdf.ln(2)

    pdf.output(str(path))


if __name__ == "__main__":
    out_dir = Path(__file__).resolve().parents[1] / "data" / "samples"
    out_dir.mkdir(parents=True, exist_ok=True)
    make_assignment(out_dir / "assignment.pdf")
    print("已生成:", out_dir / "assignment.pdf")
