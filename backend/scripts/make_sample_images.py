"""生成多模态演示/测试图片：一张会议通知 + 一张简易周课表。

用法（在 backend/ 目录）：
    .venv/Scripts/python scripts/make_sample_images.py

输出到 backend/data/samples/：
- notice.png    会议通知（单次日程：具体日期时间地点）
- timetable.png 周课表（含学期起止与双周课，用于批量导入演示）

生成后可在前端 Copilot 点 📎 上传，体验「截图导入日程」。
"""
import sys
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

# Windows 微软雅黑/黑体优先，Linux 退化到 DejaVu（无中文字形时仅影响演示图美观）
FONT_PATHS = [
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def _font(size: int):
    for p in FONT_PATHS:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


def make_notice(path: Path) -> None:
    img = Image.new("RGB", (760, 430), "#ffffff")
    d = ImageDraw.Draw(img)
    d.text((260, 30), "会 议 通 知", font=_font(36), fill="#111111")
    lines = [
        "主题：Q4 项目评审会",
        "时间：2026年12月10日（周四）14:00 - 16:00",
        "地点：办公楼 301 会议室",
        "参会人员：项目组全体成员",
        "请提前 10 分钟到场，携带项目材料。",
    ]
    y = 120
    for line in lines:
        d.text((60, y), line, font=_font(24), fill="#222222")
        y += 56
    img.save(path)


def make_timetable(path: Path) -> None:
    img = Image.new("RGB", (1000, 580), "#ffffff")
    d = ImageDraw.Draw(img)
    d.text((300, 20), "2026-2027 学年秋季学期课表", font=_font(30), fill="#111111")
    d.text((60, 70), "学期时间：2026年9月7日 — 2027年1月15日", font=_font(22), fill="#444444")

    days = ["周一", "周二", "周三", "周四", "周五"]
    x0, y0 = 140, 120
    col_w, row_h = 165, 95
    row_labels = [
        "1-2节\n08:00-09:40",
        "3-4节\n10:00-11:40",
        "5-6节\n14:00-15:40",
        "7-8节\n16:00-17:40",
    ]
    for i, day in enumerate(days):
        d.rectangle([x0 + i * col_w, y0, x0 + (i + 1) * col_w, y0 + row_h * 4], outline="#999999")
        d.text((x0 + i * col_w + 58, y0 + 6), day, font=_font(20), fill="#111111")
    for r, label in enumerate(row_labels):
        d.multiline_text((12, y0 + r * row_h + 24), label, font=_font(16), fill="#444444")
        d.line([x0, y0 + (r + 1) * row_h, x0 + 5 * col_w, y0 + (r + 1) * row_h], fill="#cccccc")

    # (列=星期, 行=节次, 文本)
    courses = [
        (0, 0, "高等数学\n教三301\n王老师"),
        (2, 1, "大学英语\n教一101\n李老师"),
        (4, 2, "数据结构\n教二205\n张老师"),
        (1, 3, "线性代数(双周)\n教三102\n赵老师"),
    ]
    for col, row, text in courses:
        d.multiline_text(
            (x0 + col * col_w + 20, y0 + row * row_h + 14), text, font=_font(16), fill="#1a1a1a"
        )
    img.save(path)


if __name__ == "__main__":
    out_dir = Path(__file__).resolve().parents[1] / "data" / "samples"
    out_dir.mkdir(parents=True, exist_ok=True)
    make_notice(out_dir / "notice.png")
    make_timetable(out_dir / "timetable.png")
    print("已生成:", out_dir / "notice.png")
    print("已生成:", out_dir / "timetable.png")
