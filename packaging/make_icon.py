"""產生 App 圖示（藍底、取景框裡的箱子格子；不含任何遊戲圖像）。用法：python make_icon.py <輸出.icns 或 .ico>"""
import os
import shutil
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw


def draw(size: int = 1024) -> Image.Image:
    """藍底圓角方塊；中間是箱子格子（有的填滿、有的空著），外面是相機取景框的四個角。"""
    ss = 4                                  # 先畫大再縮小，邊緣才平滑
    S = size * ss
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    m = S * 0.08
    d.rounded_rectangle([m, m, S - m, S - m], radius=S * 0.18, fill=(37, 99, 235))
    white = (255, 255, 255)

    # 取景框四角
    fx0, fy0, fx1, fy1 = S * 0.21, S * 0.25, S * 0.79, S * 0.75
    arm, w = S * 0.11, S * 0.032
    for cx, cy, dx, dy in ((fx0, fy0, 1, 1), (fx1, fy0, -1, 1), (fx0, fy1, 1, -1), (fx1, fy1, -1, -1)):
        hx = sorted([cx, cx + dx * arm]); vy = sorted([cy, cy + dy * arm])
        d.rounded_rectangle([hx[0] - w / 2, cy - w / 2, hx[1] + w / 2, cy + w / 2], radius=w / 2, fill=white)
        d.rounded_rectangle([cx - w / 2, vy[0] - w / 2, cx + w / 2, vy[1] + w / 2], radius=w / 2, fill=white)

    # 箱子格子
    cols, rows = 4, 3
    gx0, gy0, gx1, gy1 = S * 0.30, S * 0.335, S * 0.70, S * 0.665
    cw, ch = (gx1 - gx0) / cols, (gy1 - gy0) / rows
    filled = {(0, 0), (1, 0), (3, 0), (0, 1), (2, 1), (1, 2)}
    for r in range(rows):
        for c in range(cols):
            x, y = gx0 + c * cw, gy0 + r * ch
            box = [x + cw * 0.1, y + ch * 0.1, x + cw * 0.9, y + ch * 0.9]
            if (c, r) in filled:
                d.rounded_rectangle(box, radius=cw * 0.18, fill=white)
            else:
                d.rounded_rectangle(box, radius=cw * 0.18, outline=(255, 255, 255, 140), width=max(2, S // 170))
    return im.resize((size, size), Image.LANCZOS)


def main(out: str) -> None:
    im = draw()
    if out.endswith(".ico"):
        im.save(out, sizes=[(s, s) for s in (16, 32, 48, 64, 128, 256)])
        return
    tmp = tempfile.mkdtemp()
    iconset = os.path.join(tmp, "boxcount.iconset")
    os.makedirs(iconset)
    for s in (16, 32, 128, 256, 512):
        im.resize((s, s), Image.LANCZOS).save(os.path.join(iconset, f"icon_{s}x{s}.png"))
        im.resize((s * 2, s * 2), Image.LANCZOS).save(os.path.join(iconset, f"icon_{s}x{s}@2x.png"))
    subprocess.run(["iconutil", "-c", "icns", iconset, "-o", out], check=True)
    shutil.rmtree(tmp)


if __name__ == "__main__":
    main(sys.argv[1])
