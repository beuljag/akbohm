"""악보함 아이콘: Tide 파랑 둥근 사각형 + 흰 이음 음표 + 악보 줄."""
import os
from PIL import Image, ImageDraw

S = 1024
here = os.path.dirname(os.path.abspath(__file__))
out = os.path.dirname(here)

img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
# 바탕: 위는 blue-400, 아래는 blue-600 로 아주 옅은 세로 그라데이션
bg = Image.new("RGBA", (S, S))
top, bot = (0x2A, 0x85, 0xD6), (0x15, 0x5E, 0xA3)
d = ImageDraw.Draw(bg)
for y in range(S):
    t = y / (S - 1)
    d.line([(0, y), (S, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bot)) + (255,))
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle([40, 40, S - 40, S - 40], radius=220, fill=255)
img.paste(bg, (0, 0), mask)

d = ImageDraw.Draw(img)
W = (255, 255, 255, 255)
# 악보 줄 (옅게)
lines = Image.new("RGBA", (S, S), (0, 0, 0, 0))
ld = ImageDraw.Draw(lines)
for i in range(5):
    y = 300 + i * 105
    ld.line([(150, y), (S - 150, y)], fill=(255, 255, 255, 70), width=14)
img.alpha_composite(lines)

# 음표 머리 (기울인 타원)
def head(cx, cy):
    h = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    ImageDraw.Draw(h).ellipse([45, 85, 255, 215], fill=W)
    h = h.rotate(24, resample=Image.BICUBIC)
    img.alpha_composite(h, (cx - 150, cy - 150))

hx1, hy1 = 345, 720
hx2, hy2 = 690, 650
head(hx1, hy1)
head(hx2, hy2)
sw = 44
# 기둥
d.rectangle([hx1 + 58, 300, hx1 + 58 + sw, hy1 - 20], fill=W)
d.rectangle([hx2 + 58, 230, hx2 + 58 + sw, hy2 - 20], fill=W)
# 이음줄(빔)
d.polygon([(hx1 + 58, 300), (hx2 + 58 + sw, 230), (hx2 + 58 + sw, 340), (hx1 + 58, 410)], fill=W)

img.save(os.path.join(out, "icon.png"))
small = img.resize((256, 256), Image.LANCZOS)
small.save(os.path.join(out, "icon.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
img.resize((512, 512), Image.LANCZOS).save(os.path.join(out, "icon.png"))
print("ok")
