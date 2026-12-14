"""產生 App 圖示（藍底、白色箱子格線；不含任何遊戲圖像）。用法：python make_icon.py <輸出.icns 或 .ico>"""
import os
import shutil
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw


def draw(size: int = 1024) -> Image.Image:
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    m = size * 0.08
    d.rounded_rectangle([m, m, size - m, size - m], radius=size * 0.18, fill=(37, 99, 235))
    cols, rows = 4, 3
    gx0, gy0, gx1, gy1 = size * 0.2, size * 0.27, size * 0.8, size * 0.73
    cw, ch = (gx1 - gx0) / cols, (gy1 - gy0) / rows
    filled = {(0, 0), (1, 0), (3, 0), (0, 1), (2, 1), (1, 2)}
    for r in range(rows):
        for c in range(cols):
            x, y = gx0 + c * cw, gy0 + r * ch
            box = [x + cw * 0.1, y + ch * 0.1, x + cw * 0.9, y + ch * 0.9]
            if (c, r) in filled:
                d.rounded_rectangle(box, radius=cw * 0.18, fill=(255, 255, 255))
            else:
                d.rounded_rectangle(box, radius=cw * 0.18, outline=(255, 255, 255, 150), width=max(2, size // 128))
    return im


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
