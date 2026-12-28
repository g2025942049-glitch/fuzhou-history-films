"""《铁与忠魂》公开版。读取逐镜字幕和随附图像，不加载录音。"""
import json
import argparse, math, os, random, re, shutil, subprocess, sys, tempfile, threading
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parent
W, H = 1920, 1080
FPS = 24
INK, BROWN, RED = (45, 32, 22), (115, 85, 58), (140, 40, 30)
A = "assets/archive/"
K = W / 960
SUBY = int(H * 0.85)            # 底部 15% 为字幕区，纸片和角标都不进入
SLIDE = 0.7                     # 纸片入场时长（秒）
LIFT = 0.035                    # 入场起点的抬起放大量
CLEAR = 0.3                     # 桌面镜接桌面镜时，旧纸片在镜尾淡出收桌
EDGE = 0.3                      # 涉及全幅或黑场的镜头边界做黑场淡入淡出
FIRST = 0.2                     # 每镜第一张纸的入场时刻
# 入场方向：(水平位移占画宽, 垂直位移占画高, 起始转角°)，落定时位移和转角归零。
FROM_R, FROM_L, FROM_B = (0.24, 0.04, -5.0), (-0.24, 0.05, 5.0), (0.05, 0.26, -4.0)
# 镜头边界：不以桌面开场 / 不以桌面收尾的镜。其余镜接镜时木桌不动，只换纸片。01 以碑照落桌收尾。
NODESK_START = {"01", "24", "25", "26"}
NODESK_END = {"23", "24", "25", "26"}
NOCHAP = {"01", "03", "21", "24", "25", "26"}
CARD01 = (26, 24, 224, 126)     # 开场碑照落桌后的内框（z 单位：x, y, w, h），02 镜开场时仍在桌面左上角
# 04 镜地图：1933 年《中华民国分省新图》原图像素坐标。天津、福州（闽侯）取图上城市符号，北圻圈以河内为中心略偏西北。
GLOW_BOX = (340, 276, 460, 624)  # 开场碑刻停稳后画面上“馬江黯默”四字的范围（1920×1080 像素）
PIN = "assets/generated/pushpin_top.png"      # Codex CLI 生成的红色图钉（白底），抠底后按到地图标注点上
PIN_H, PIN_CUT = 42, 0.70        # 图钉高度（z 单位）；原图只取上部 70%，剪掉露出的针，看起来已扎进纸里
# 08–12 镜贯穿的锚地图：区域与点位按图上舰位量取；阶段按旁白关键词出现，出现后一直留到 12 镜
ANCH = ("08", "09", "10", "11", "12")
ANCH_ZONES = {
    "cn": [(420, 175), (495, 185), (525, 300), (530, 450), (545, 575), (450, 590), (335, 565), (315, 450), (325, 320), (380, 215)],
    "cn3": [(1345, 600), (1355, 660), (1225, 775), (1095, 890), (1040, 865), (1165, 725)],
    "frg": [(445, 688), (560, 675), (795, 748), (805, 805), (765, 915), (595, 900), (465, 835), (435, 760)],
    "frc": [(1205, 500), (1285, 512), (1160, 665), (1005, 795), (930, 772), (1045, 640)],
}
ANCH_ROUTE = [(1660, 150), (1460, 330), (1270, 560), (1030, 700), (800, 690), (640, 650)]
ANCH_PTS = {"pagoda": (842, 566), "arsenal": (548, 160), "custom": (1076, 1056), "yangwu": (505, 548), "t46": (500, 795), "t45": (595, 870)}
# (镜号, 旁白关键词, 兜底脚本时刻, 阶段)
ANCH_STAGES = [("08", "陆续驶入", 139.5, "route"), ("08", "停在马尾", 141.0, "fr"), ("08", "福建船政水师", 142.5, "cn"),
               ("09", "地形", 159.0, "terrain"), ("09", "但法方", 170.5, "custom"),
               ("10", "开火", 191.5, "fire"), ("11", "杆雷艇", 199.5, "yangwu"), ("11", "炮火同时", 201.5, "hit")]
# 罗瓦尔《孤拔舰队》1886 年第 120 页两段原文（页面原图像素框）与译文
LOIR_A = ((500, 1955, 2460, 2735), "此处闽江宽不到 1000 米，两支舰队相距只有几百米。而且受水深所限，三艘吃水 5 至 6 米的法国大巡洋舰，除非涨潮，否则开不到 Volta 一带。")
LOIR_B = ((500, 930, 2460, 1362), "至于杆雷艇，则藏在一条小河里，河口靠近海关大楼，在罗星塔对岸。")
MAP_CROP = (1655, 1434, 4964, 4302)
MAP_PTS = {"tj": (3901, 1954), "fz": (4267, 3316), "bq": (3000, 3890)}
# 素材：文件、标题、年代、作者／收藏、许可。画面只用短角标，完整记录见 sources.json。
SRC = json.loads((ROOT / "sources.json").read_text(encoding="utf-8"))
TYPE_ROWS = (("铁与忠魂", 1.4, 0.32, 64, 0.42), ("1884｜马江", 3.5, 0.16, 24, 0.55))
TYPE_END = 7.9                  # 片名在版画段中淡出，碑刻段画面干净
END_CREDIT = ("铁与忠魂", "一八八四年 · 马江")
END_NOTE = "江水还在流。碑上的字，留给后来的人读。"
ARGS = FF = None
LOCK = threading.Lock()         # 文字绘制和读图串行，逐帧合成与编码并行

def sec(t):
    m, s = t.split(":"); return int(m) * 60 + float(s)

def fmt(t):
    m, s = divmod(t, 60)
    return f"{int(m):02d}:{s:04.1f}" if abs(s - round(s)) > 1e-6 else f"{int(m):02d}:{int(round(s)):02d}"

def run(cmd):
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"命令失败（{r.returncode}）：{' '.join(map(str, cmd[:8]))} …\n{r.stderr[-3000:]}")
    return r.stdout

@lru_cache(None)
def font(size):
    for p in (ARGS.font, "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/simsun.ttc",
              "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/System/Library/Fonts/PingFang.ttc"):
        if p and Path(p).exists(): return ImageFont.truetype(p, size)
    sys.exit("未找到中文字体，请用 --font 指定")

@lru_cache(None)
def desk():
    p = ROOT / "assets/desk/archival-wood-desk-v1.png"
    if p.exists(): return ImageOps.fit(Image.open(p).convert("RGB"), (W, H), Image.LANCZOS).convert("RGBA")
    print("警告：缺少木桌背景，改用纯色", flush=True); return Image.new("RGBA", (W, H), (74, 52, 36, 255))

def z(v): return max(1, int(round(v * K)))

@lru_cache(None)
def F(size): return font(z(size))

@lru_cache(None)
def serif(size):
    """打字机片名用宋体，缺字体时退回正文字体。"""
    for p in ("C:/Windows/Fonts/simsun.ttc", "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc", "/System/Library/Fonts/Songti.ttc"):
        if Path(p).exists(): return ImageFont.truetype(p, z(size))
    return F(size)

TOK = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-–:/'’]*|《[^》]{1,12}》|.", re.S)
NOHEAD, NOTAIL, BRK = "，。、；：！？）》」』”’…%｜", "（《「『“‘", "，、；：｜）》"

def tokens(t):
    out = []
    for m in TOK.finditer(t):
        k = m.group()
        if out and (k[0] in NOHEAD or out[-1][-1] in NOTAIL): out[-1] += k
        else: out.append(k)
    return out

def fit(d, text, f, maxw):
    out = []
    for seg in str(text).split("\n"):
        cur = []
        for k in tokens(seg):
            if cur and d.textlength("".join(cur) + k, font=f) > maxw:
                cut = max((i + 1 for i, x in enumerate(cur) if x[-1] in BRK), default=0)
                if cut * 2 < len(cur): cut = len(cur)
                out.append("".join(cur[:cut]).strip()); cur = cur[cut:]
            cur.append(k)
        out.append("".join(cur).strip())
    return out

def chunks(text):
    out = []
    for sent in re.findall(r"[^。！？；]+[。！？；]?", text):
        sent = sent.strip()
        while len(sent) > 36:
            cut = max(sent.rfind("，", 0, 36), sent.rfind("、", 0, 36))
            cut = cut + 1 if cut >= 10 else 34
            while cut > 10 and sent[cut - 1].isascii() and sent[cut].isascii() and sent[cut].isalnum(): cut -= 1
            if sent[cut] in NOHEAD: cut += 1
            out.append(sent[:cut]); sent = sent[cut:]
        if sent.strip("。，；、 "): out.append(sent)
    return out

def para(d, x, y, text, size, maxw, fill=INK, center=False):
    f = F(size); lh = int(z(size) * 1.4)
    for l in fit(d, text, f, maxw):
        if center: d.text((x + maxw / 2, y), l, font=f, fill=fill, anchor="ma")
        else: d.text((x, y), l, font=f, fill=fill)
        y += lh
    return y

def dash(d, a, b, fill, width):
    (x0, y0), (x1, y1) = a, b; n = max(2, int(((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5 / z(10)))
    for i in range(0, n, 2):
        d.line((x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n,
                x0 + (x1 - x0) * (i + 1) / n, y0 + (y1 - y0) * (i + 1) / n), fill=fill, width=width)

# ---------- 合成工具 ----------

def comp(base, im, x, y):
    """alpha_composite，允许图层部分在画外（入场起点）。"""
    x, y = int(round(x)), int(round(y))
    l, t = max(0, -x), max(0, -y)
    r, b = min(im.width, base.width - x), min(im.height, base.height - y)
    if r > l and b > t: base.alpha_composite(im, (x + l, y + t), (l, t, r, b))

def fade_rgba(im, a):
    im = im.copy(); im.putalpha(im.getchannel("A").point([int(v * a) for v in range(256)])); return im

def shadow(base, im, cx, cy, blur, alpha):
    """以 im 的不透明区域投影，中心在 (cx, cy)。在 1/4 尺寸上模糊以省时。"""
    q = 4; m = (int(blur * 2) // q + 1) * q
    sw, sh = (im.width + 2 * m) // q, (im.height + 2 * m) // q
    small = Image.new("L", (sw, sh), 0)
    small.paste(im.getchannel("A").resize((max(1, im.width // q), max(1, im.height // q)), Image.BILINEAR), (m // q, m // q))
    mask = small.filter(ImageFilter.GaussianBlur(blur / q)).resize((sw * q, sh * q), Image.BILINEAR)
    lay = Image.new("RGBA", mask.size, (0, 0, 0, 0)); lay.putalpha(mask.point([int(v * alpha) for v in range(256)]))
    comp(base, lay, cx - im.width / 2 - m, cy - im.height / 2 - m)

def stamp(base, im, cx, cy):
    shadow(base, im, cx + z(9), cy + z(11), z(8), 0.55); comp(base, im, cx - im.width / 2, cy - im.height / 2)

def load(p):
    im = Image.open(p); im.draft("RGB", (W * 2, W * 2)); return im.convert("RGB")

def get(key):
    e = SRC.get(key)
    if not e: return None, None
    rel, *meta = e
    meta = "｜".join(meta); p = ROOT / A / rel
    if not p.is_file(): return None, f"原件待补｜{rel}｜{meta}"
    return load(p), meta

def ink_print(img, crop=None):
    """白底黑剪影“印”到旧纸色上：黑处为墨色、白处为纸色，可先按比例裁切。"""
    if crop: img = img.crop((int(img.width * crop[0]), int(img.height * crop[1]), int(img.width * crop[2]), int(img.height * crop[3])))
    return ImageOps.colorize(ImageOps.grayscale(img.convert("RGB")), (48, 36, 26), (234, 223, 198)).convert("RGBA")

def drop(sc, use, key, c, t0, frm, lab, al="r", crop=None, size=(330, 230), until=None, cap=1.8):
    """一张小照片落桌并贴签：可裁切（去水印），until 时随签一起收走。缺图返回 None。"""
    im, m = get(key)
    if im is None: return None
    if crop: im = im.crop((int(im.width * crop[0]), int(im.height * crop[1]), int(im.width * crop[2]), int(im.height * crop[3])))
    q = sc.add(card(im, z(size[0]), z(size[1]), cap=cap), c, t0, frm, t1=until); use(m); sc.lab(q, [lab], align=al)
    return q

def paper(w, h):
    p = Image.blend(Image.new("RGB", (w, h), (234, 223, 198)), Image.effect_noise((w, h), 30).convert("RGB"), 0.07)
    ImageDraw.Draw(p).rectangle((z(6), z(6), w - z(7), h - z(7)), outline=(190, 170, 135), width=z(1))
    return p

def trim(img, thr=70):
    """裁掉扫描件四周的黑底（馆藏翻拍常见）。"""
    bb = img.convert("L").point(lambda v: 255 if v > thr else 0).getbbox()
    return img.crop(bb) if bb else img

def card(img, maxw, maxh, title="", border=None, cap=1.6):
    """照片等比缩进 maxw×maxh（像素，含白边），小图最多放大 cap 倍。缺图时返回原制占位纸。"""
    if img is None:
        p = paper(int(maxw * 0.8), int(maxh * 0.7)); d = ImageDraw.Draw(p)
        para(d, z(24), z(30), title or "原件待补", 26, p.width - z(48))
        d.text((z(24), p.height - z(20)), "原件待补，本段以原制字卡示意", font=F(16), fill=RED, anchor="ls")
        return p.convert("RGBA")
    b = z(10) if border is None else border
    r = min((maxw - 2 * b) / img.width, (maxh - 2 * b) / img.height, cap)
    im = img.resize((max(1, round(img.width * r)), max(1, round(img.height * r))), Image.LANCZOS)
    if b: im = ImageOps.expand(im, b, fill=(238, 232, 216))
    return im.convert("RGBA")

def on_paper(img, maxw, maxh, title=""):
    if img is None: return card(None, maxw, maxh, title)
    pc = card(img, maxw - z(24), maxh - z(20), border=0)
    pp = paper(pc.width + z(24), pc.height + z(20)).convert("RGBA"); pp.alpha_composite(pc, (z(12), z(10)))
    return pp

def sheet(draw, w=760, h=340):
    p = paper(z(w), z(h)); draw(ImageDraw.Draw(p), p.width, p.height); return p.convert("RGBA")

def note(rows, w, h, center=False):
    def draw(d, pw, ph):
        y = z(18)
        for text, size, fill in rows: y = para(d, z(16), y, text, size, pw - z(32), fill, center) + z(6)
    return sheet(draw, w, h)

def tag_img(text, color=INK, dark=False):
    """奶白小签（桌面）或半透明深色角标（全幅）。"""
    d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1))); s = 13
    while s > 10 and d0.textlength(text, font=F(s)) > W * 0.5: s -= 1
    f = F(s); w, h = int(d0.textlength(text, font=f) + 0.5) + z(16), z(s + 11)
    im = Image.new("RGBA", (w + z(3), h + z(3)), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    if dark:
        d.rounded_rectangle((0, 0, w - 1, h - 1), z(3), fill=(12, 9, 7, 165))
        fill = (232, 220, 196, 255) if color == INK else (222, 132, 112, 255)
    else:
        d.rectangle((z(3), z(3), w + z(3) - 1, h + z(3) - 1), fill=(0, 0, 0, 70))
        d.rectangle((0, 0, w - 1, h - 1), fill=(241, 234, 216, 255), outline=(178, 158, 124, 255))
        fill = color + (255,)
    d.text((z(8), h / 2), text, font=f, fill=fill, anchor="lm")
    return im

def dark_body(img):
    bg = ImageOps.fit(img, (max(1, W // 16), max(1, H // 16)), Image.BILINEAR).resize((W, H), Image.BILINEAR)
    return Image.blend(bg.filter(ImageFilter.GaussianBlur(z(6))), Image.new("RGB", (W, H)), 0.7).convert("RGBA")

def full_photo(img):
    """全幅段延续 V2：横图满幅，竖图（碑刻）居中并以同图压暗延展两侧；不进字幕区。"""
    if img is None: return Image.new("RGBA", (W, H), (10, 8, 6, 255))
    if img.width > img.height: return ImageOps.fit(img, (W, H), Image.LANCZOS).convert("RGBA")
    base = dark_body(img); hh = SUBY - z(16)
    stamp(base, card(img, W, hh, border=0, cap=4.0), W / 2, z(8) + hh / 2)
    return base

def tone(img, k=0.86):
    """开场统一为压暗的褐灰单色。"""
    g = ImageOps.autocontrast(img.convert("L"), cutoff=1)
    return ImageOps.colorize(g, (10, 8, 6), (int(232 * k), int(220 * k), int(196 * k)))

@lru_cache(None)
def vignette():
    m = Image.new("L", (W // 8, H // 8), 0)
    ImageDraw.Draw(m).ellipse((-W // 40, -H // 40, W // 8 + W // 40, H // 8 + H // 40), fill=255)
    m = ImageOps.invert(m.filter(ImageFilter.GaussianBlur(W // 70))).resize((W, H), Image.BILINEAR)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); lay.putalpha(m.point([int(v * 0.62) for v in range(256)]))
    return lay

# ---------- 图层：纸片、推移影像、划线、落桌、角标 ----------

class Piece:
    """一张纸片。full=True 时为整帧图层（片名、全幅现代影像、片尾），只做切入或淡入淡出。"""
    def __init__(self, im, c, t0, t1=None, frm=FROM_R, fin=SLIDE, fout=0.3, full=False):
        self.im, self.c, self.t0, self.t1, self.frm = im, c, t0, t1, frm
        self.fin, self.fout, self.full, self._st = fin, fout, full, None

    @property
    def rect(self):
        x, y = round(self.c[0] - self.im.width / 2), round(self.c[1] - self.im.height / 2)
        return x, y, x + self.im.width, y + self.im.height

    def state(self, t):
        if t < self.t0 or (self.t1 is not None and t >= self.t1): return None
        a = 1.0
        if self.t1 is not None and self.fout: a = min(a, (self.t1 - t) / self.fout)
        if self.full:
            if self.fin: a = min(a, (t - self.t0) / self.fin)
            return 1.0, round(max(a, 0.0), 3)
        u = min(1.0, (t - self.t0) / SLIDE)
        return round(1 - (1 - u) ** 3, 4), round(max(0.0, min(a, u / 0.25)), 3)  # 缓出三次曲线，无回弹

    def settled(self):
        if self._st is None:
            m = z(36); x, y = self.rect[:2]
            cv = Image.new("RGBA", (self.im.width + 2 * m, self.im.height + 2 * m), (0, 0, 0, 0))
            shadow(cv, self.im, cv.width / 2 + z(9), cv.height / 2 + z(11), z(8), 0.55)
            cv.alpha_composite(self.im, (m, m)); self._st = (cv, x - m, y - m)
        return self._st

    def draw(self, fr, st):
        e, a = st
        if self.full: comp(fr, self.im if a >= 1 else fade_rgba(self.im, a), 0, 0)
        elif e >= 1:
            cv, x, y = self.settled(); comp(fr, cv if a >= 1 else fade_rgba(cv, a), x, y)
        else: self.fly(fr, e, a)

    def fly(self, fr, e, a):
        """入场中：位移、转角、抬起放大随 1-e 归零；阴影从远、软、淡收拢到落桌状态。"""
        k = 1 - e; dx, dy, ang = self.frm; s = 1 + LIFT * k
        im = self.im.resize((max(1, round(self.im.width * s)), max(1, round(self.im.height * s))), Image.BILINEAR)
        if abs(ang * k) > 0.01: im = im.rotate(ang * k, resample=Image.BICUBIC, expand=True)
        cx, cy = self.c[0] + dx * W * k, self.c[1] + dy * H * k
        shadow(fr, im, cx + z(9) + z(16) * k, cy + z(11) + z(20) * k, z(8) + z(10) * k, (0.55 - 0.25 * k) * a)
        comp(fr, im if a >= 1 else fade_rgba(im, a), cx - im.width / 2, cy - im.height / 2)

class Pan:
    """整帧推移影像：在源图上移动 16:9 取景窗。a、b 为起止 (窗高占源图高, 中心 x, 中心 y)，均为比例。
    stop 给定时，取景窗在 stop 前缓出减速停稳，之后静止到 t1（供划线等需要画面稳定的动作）。"""
    full = True
    def __init__(self, im, t0, t1, a, b, fin=0.6, stop=None):
        self.im, self.t0, self.t1, self.a, self.b, self.fin, self.stop = im, t0, t1, a, b, fin, stop

    def state(self, t):
        if t < self.t0 or t >= self.t1: return None
        a = min(1.0, (t - self.t0) / self.fin) if self.fin else 1.0
        if self.stop is None: return round((t - self.t0) / (self.t1 - self.t0), 5), round(a, 3)
        u = min(1.0, (t - self.t0) / (self.stop - self.t0))
        return round(1 - (1 - u) ** 3, 5), round(a, 3)

    def frame(self, u):
        hf, fx, fy = (p + (q - p) * u for p, q in zip(self.a, self.b))
        ww = min(hf * self.im.height * W / H, self.im.width); wh = ww * H / W
        cx = min(max(fx * self.im.width, ww / 2), self.im.width - ww / 2)
        cy = min(max(fy * self.im.height, wh / 2), self.im.height - wh / 2)
        return self.im.resize((W, H), Image.BILINEAR, box=(cx - ww / 2, cy - wh / 2, cx + ww / 2, cy + wh / 2)).convert("RGBA")

    def draw(self, fr, st):
        u, a = st; f = self.frame(u); comp(fr, f if a >= 1 else fade_rgba(f, a), 0, 0)

class Glow:
    """白色荧光自上而下扫过一列碑字，扫完停住。im 为预先算好的高亮层，xy 为其左上角。"""
    full = True
    def __init__(self, im, xy, t0, t1, dur=0.8):
        self.im, self.xy, self.t0, self.t1, self.dur = im, xy, t0, t1, dur

    def state(self, t):
        if t < self.t0 or t >= self.t1: return None
        u = min(1.0, (t - self.t0) / self.dur); return round(1 - (1 - u) ** 2, 4), 1.0

    def draw(self, fr, st):
        h = int(self.im.height * st[0])
        if h > 0: comp(fr, self.im.crop((0, 0, self.im.width, h)), *self.xy)

class Pins:
    """图钉依次按到地图上：从略高处落下、放大回原大，影子由远而软收拢到钉脚。pins 为 [(钉脚 x, y, 起始秒)]。"""
    full, top = True, True
    def __init__(self, sprite, foot, pins, dur=0.3):
        self.sprite, self.foot, self.pins, self.dur, self.t0 = sprite, foot, pins, dur, min(p[2] for p in pins)
        self.shade = Image.new("RGBA", sprite.size, (20, 12, 6, 0)); self.shade.putalpha(sprite.getchannel("A"))
        self.shade = self.shade.filter(ImageFilter.GaussianBlur(z(2)))

    def state(self, t):
        if t < self.t0: return None
        return tuple(round(min(1.0, max(0.0, (t - t0) / self.dur)), 3) for _, _, t0 in self.pins), 1.0

    def draw(self, fr, st):
        for (x, y, _), e in zip(self.pins, st[0]):
            if e <= 0: continue
            k = (1 - e) ** 2; sc = 1 + 0.4 * k
            sp, sh = (im.resize((round(im.width * sc), round(im.height * sc)), Image.LANCZOS) for im in (self.sprite, self.shade))
            fx, fy = self.foot[0] * sc, self.foot[1] * sc
            a = min(1.0, e / 0.4)
            comp(fr, fade_rgba(sh, (0.5 - 0.3 * k) * a), round(x - fx + z(4) + z(16) * k), round(y - fy + z(3) + z(12) * k))
            comp(fr, sp if a >= 1 else fade_rgba(sp, a), round(x - fx), round(y - fy - z(28) * k))

@lru_cache(None)
def pin_sprite():
    """读白底图钉图：从四角泛洪去掉白底（帽上高光不受影响），裁到图钉、缩到 PIN_H 高；钉脚取最低处。"""
    p = ROOT / PIN
    if not p.exists(): return None
    im = Image.open(p).convert("RGB"); im = im.crop((0, 0, im.width, int(im.height * PIN_CUT))); w, h = im.size
    bg = im.convert("L").point(lambda v: 255 if v > 180 else 0)          # 连同浅灰投影一起当背景
    for c in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        if bg.getpixel(c) == 255: ImageDraw.floodfill(bg, c, 128)
    alpha = bg.point(lambda v: 0 if v == 128 else 255).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(1.2))
    im = im.convert("RGBA"); im.putalpha(alpha); im = im.crop(alpha.getbbox())
    s = z(PIN_H) / im.height; im = im.resize((max(1, round(im.width * s)), z(PIN_H)), Image.LANCZOS)
    a = im.getchannel("A"); row = [x for x in range(im.width) if a.getpixel((x, im.height - 2)) > 128]
    return im, ((min(row) + max(row)) / 2 if row else im.width / 2, im.height - z(2))

def glow_layer(frame, box):
    """取画面 box 内比周围暗的笔画作遮罩，字心提亮为暖白、外加柔光与极淡的荧光底带。"""
    g = ImageOps.grayscale(frame.crop(box).convert("RGB"))
    ink = ImageChops.subtract(g.filter(ImageFilter.BoxBlur(z(14))), g).point(lambda v: max(0, min(255, (v - 10) * 14)))
    ink = ink.filter(ImageFilter.GaussianBlur(1))
    pad = z(10); size = (ink.width + 2 * pad, ink.height + 2 * pad)
    band = Image.new("L", size, 0)
    ImageDraw.Draw(band).rounded_rectangle((pad // 2, pad // 2, size[0] - pad // 2, size[1] - pad // 2), z(8), fill=34)
    base = Image.new("RGBA", size, (255, 252, 240, 0)); base.putalpha(band.filter(ImageFilter.GaussianBlur(z(5))))
    core = Image.new("L", size, 0); core.paste(ink, (pad, pad))
    halo = core.filter(ImageFilter.GaussianBlur(z(6))).point(lambda v: min(255, int(v * 1.6)))
    for m, c in ((halo, (255, 250, 228)), (core, (255, 255, 250))):
        lay = Image.new("RGBA", size, c + (0,)); lay.putalpha(m); base = Image.alpha_composite(base, lay)
    return base, (box[0] - pad, box[1] - pad)

class Shrink:
    """整帧画面缩成一张照片卡，落到桌面指定内框；桌面由下层图层提供。"""
    full = True
    def __init__(self, frame, cardim, rect, t0, dur=0.8):
        self.f, self.card, self.rect, self.t0, self.t1, self.dur = frame.convert("RGB"), cardim, rect, t0, None, dur
        self.b = (cardim.width - rect[2]) // 2

    def state(self, t):
        if t < self.t0: return None
        u = min(1.0, (t - self.t0) / self.dur); return round(u * u * (3 - 2 * u), 4), 1.0

    def draw(self, fr, st):
        e = st[0]; x, y, w, h = self.rect
        if e >= 1: stamp(fr, self.card, x + w / 2, y + h / 2); return
        k = 1 - e; ww, hh = W + (w - W) * e, H + (h - H) * e
        cx, cy = W / 2 + (x + w / 2 - W / 2) * e, H / 2 + (y + h / 2 - H / 2) * e
        bb = max(1, round(self.b * ww / w))
        im = ImageOps.expand(self.f.resize((max(1, round(ww)), max(1, round(hh))), Image.BILINEAR), bb, fill=(238, 232, 216)).convert("RGBA")
        shadow(fr, im, cx + z(9) + z(16) * k, cy + z(11) + z(20) * k, z(8) + z(10) * k, 0.55 * e)
        comp(fr, im, cx - im.width / 2, cy - im.height / 2)

class Typed:
    """开场打字机：每行按字逐个显出，位置固定；打完留住，到 t1 前整体淡出。
    rows 为 [(前 1…n 字各自的图, 起打秒, 每字间隔, (x, y))]，逐字前缀图在锁内预先画好，不靠裁切，后面的字不会露边。"""
    full = True
    def __init__(self, rows, t1, fout=0.5):
        self.rows, self.t0, self.t1, self.fout = rows, min(r[2] for r in rows), t1, fout

    def state(self, t):
        if t < self.t0 or t >= self.t1: return None
        n = tuple(0 if t < r[1] else min(len(r[0]), int((t - r[1]) / r[2]) + 1) for r in self.rows)
        return n, round(min(1.0, (self.t1 - t) / self.fout), 3)

    def draw(self, fr, st):
        n, a = st
        for (ims, _, _, (x, y)), k in zip(self.rows, n):
            if k: comp(fr, ims[k - 1] if a >= 1 else fade_rgba(ims[k - 1], a), x, y)

class Tag:
    """静止的文字签或标注层：位置固定，只淡入淡出；位置被夹在画内且高于字幕区。"""
    def __init__(self, text, im, xy, t0, t1=None):
        x = min(max(z(12), xy[0]), W - im.width - z(12)); y = min(max(z(10), xy[1]), SUBY - im.height - z(6))
        self.text, self.im, self.xy, self.t0, self.t1 = text, im, (int(x), int(y)), t0, t1

    def alpha(self, t):
        if t < self.t0 or (self.t1 is not None and t >= self.t1): return 0.0
        a = min(1.0, (t - self.t0) / 0.25)
        if self.t1 is not None: a = min(a, (self.t1 - t) / 0.2)
        return round(a, 3)

class Scene:
    def __init__(self, bg, is_desk=True):
        self.bg, self.desk, self.pieces, self.tags, self.srcs, self.subs, self.clear = bg, is_desk, [], [], [], [], False

    def add(self, im, c, t0, frm=FROM_R, t1=None, fout=0.3):
        p = Piece(im, c, t0, t1, frm, fout=fout); self.pieces.append(p); return p

    def full(self, im, t0, t1=None, fin=0.0, fout=0.0):
        p = Piece(im, (W / 2, H / 2), t0, t1, fin=fin, fout=fout, full=True); self.pieces.append(p); return p

    def tag(self, text, xy, t0, t1=None, color=INK, anchor="la"):
        im = tag_img(text, color); x, y = xy
        if anchor[0] == "r": x -= im.width
        if anchor[1] == "b": y -= im.height
        self.tags.append(Tag(text, im, (x, y), t0, t1))

    def corner(self, text, t0, t1=None):
        im = tag_img(text, dark=True); self.tags.append(Tag(text, im, (W - z(16) - im.width, z(14)), t0, t1))

    def lab(self, p, texts, where="under", align="r", until=None):
        """纸片落定后在角落贴签。side=右侧自下而上叠放（竖幅原页），under=下沿外侧，放不下时压在纸角内。"""
        t0, t1 = p.t0 + SLIDE + 0.1, until if until is not None else p.t1
        items = [t if isinstance(t, tuple) else (t, INK) for t in texts]
        ims = [tag_img(t, c) for t, c in items]
        x0, y0, x1, y1 = p.rect
        if where == "side" and x1 + z(10) + max(i.width for i in ims) <= W - z(12):
            y = y1
            for (t, _), im in zip(items[::-1], ims[::-1]):
                y -= im.height; self.tags.append(Tag(t, im, (x1 + z(10), y), t0, t1)); y -= z(4)
            return
        y, x = y1 + z(6), (x1 if align == "r" else x0)
        for (t, _), im in zip(items, ims):
            if align == "r": x -= im.width
            self.tags.append(Tag(t, im, (x, y), t0, t1))
            x = x - z(8) if align == "r" else x + im.width + z(8)

    def key(self, t, d):
        g = round(min(1.0, max(0.0, (d - t) / CLEAR)), 3) if self.clear else 1.0
        si = next((j for j, (a, b, _) in enumerate(self.subs) if a <= t < b), None)
        return tuple(p.state(t) for p in self.pieces), tuple(g_.alpha(t) for g_ in self.tags), g, si

    def render(self, key):
        ps, ts, g, si = key
        fr = self.bg.copy()
        top = []
        for p, st in zip(self.pieces, ps):
            if st is None or st[1] <= 0: continue
            if getattr(p, "top", False): top.append((p, st))
            else: p.draw(fr, st)
        for tg, a in zip(self.tags, ts):
            if a > 0: comp(fr, tg.im if a >= 1 else fade_rgba(tg.im, a), *tg.xy)
        for p, st in top: p.draw(fr, st)                    # top 图层（图钉）压在角标与地图标注之上
        if g < 1: fr = Image.blend(self.bg, fr, g)
        if si is not None:
            im, (x, y) = self.subs[si][2]; comp(fr, im, x, y)
        return fr.convert("RGB")

# ---------- 原制字卡、地图标注、开场 ----------

def _796(dr, w, h):
    dr.text((w / 2, z(30)), "796", font=F(96), fill=INK, anchor="ma")
    dr.text((w / 2, z(180)), "马江昭忠祠祀名", font=F(30), fill=INK, anchor="ma")
    dr.text((w / 2, z(232)), "昭忠祠祀名口径，不等于全部阵亡人数", font=F(20), fill=BROWN, anchor="ma")

def _flow(dr, w, h):
    dr.text((w / 2, z(24)), "战后流程", font=F(26), fill=INK, anchor="ma")
    steps = (("① 两舰上撤", "开战后，伏波、艺新两舰向闽江上游撤退"), ("② 林浦", "两舰退至林浦一带"),
             ("③ 后续炮台", "此后数日，法舰沿闽江下驶，炮击沿岸炮台"))
    bw, gap = z(220), z(50); x0, y0, y1 = (w - 3 * bw - 2 * gap) // 2, z(84), z(262)
    for i, (head, body) in enumerate(steps):
        x = x0 + i * (bw + gap)
        dr.rounded_rectangle((x, y0, x + bw, y1), z(10), fill=(244, 236, 214), outline=BROWN, width=z(2))
        dr.text((x + z(14), y0 + z(14)), head, font=F(22), fill=INK)
        para(dr, x + z(14), y0 + z(56), body, 17, bw - z(28), BROWN)
        if i < 2: dr.text((x + bw + gap / 2, (y0 + y1) / 2), "→", font=F(30), fill=RED, anchor="mm")

ROLES = (("总督", "何璟", None), ("巡抚", "张兆栋", "zzd"), ("将军", "穆图善", None),
         ("会办大臣", "张佩纶", "zpl"), ("船政大臣", "何如璋", None))
ROLE_CW, ROLE_GAP, ROLE_Y = 124, 12, (70, 222)          # 人像框宽、间距、上下沿（z 单位，纸片内）

def _roles(dr, w, h):
    """五个职位各一格：上为人像框（有像的另以照片卡按上，无像的写姓名），下为职位与姓名。"""
    dr.text((w / 2, z(22)), "马江战前福建五类职位", font=F(26), fill=INK, anchor="ma")
    cw, gap = z(ROLE_CW), z(ROLE_GAP); x0 = (w - 5 * cw - 4 * gap) // 2; y0, y1 = z(ROLE_Y[0]), z(ROLE_Y[1])
    for i, (title, name, key) in enumerate(ROLES):
        x = x0 + i * (cw + gap)
        dr.rounded_rectangle((x, y0, x + cw, y1), z(6), fill=(236, 226, 202), outline=BROWN, width=z(1))
        if not key: dr.text((x + cw / 2, (y0 + y1) / 2), "\n".join(name), font=serif(26), fill=BROWN, anchor="mm", align="center", spacing=z(6))
        dr.text((x + cw / 2, y1 + z(14)), title, font=F(21), fill=INK, anchor="ma")
        dr.text((x + cw / 2, y1 + z(46)), name, font=F(17), fill=BROWN, anchor="ma")

def role_slot(i, rect):
    """第 i 格人像框在画面上的中心与大小（rect 为职位纸片落定后的位置）。"""
    cw, gap = z(ROLE_CW), z(ROLE_GAP); x0 = rect[0] + (rect[2] - rect[0] - 5 * cw - 4 * gap) // 2
    y0, y1 = rect[1] + z(ROLE_Y[0]), rect[1] + z(ROLE_Y[1])
    return (x0 + i * (cw + gap) + cw / 2, (y0 + y1) / 2), (cw, y1 - y0)

def anchor_layer(stage, ox, oy, r):
    """锚地图某一阶段的标注层（整帧透明图）。ox、oy 为地图原图左上角在画面上的位置，r 为缩放比。"""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    P = lambda xy: (ox + xy[0] * r, oy + xy[1] * r)
    RED_, CN_ = (168, 36, 26, 255), (34, 56, 92, 255)
    def zone(key, col):
        pts = [P(q) for q in ANCH_ZONES[key]]
        for a, b in zip(pts, pts[1:] + pts[:1]): dash(d, a, b, col, z(2))
    def arrow(a, b, col, w=z(2), head=z(9)):
        d.line((a, b), fill=col, width=w); ang = math.atan2(b[1] - a[1], b[0] - a[0])
        d.polygon([b, (b[0] - head * math.cos(ang - 0.45), b[1] - head * math.sin(ang - 0.45)),
                   (b[0] - head * math.cos(ang + 0.45), b[1] - head * math.sin(ang + 0.45))], fill=col)
    def label(xy, text, col=INK, anchor="lm"):
        t = tag_img(text, col); x, y = P(xy)
        x -= {"l": 0, "m": t.width / 2, "r": t.width}[anchor[0]]; y -= t.height / 2
        im.alpha_composite(t, (int(x), int(y)))
    if stage == "route":
        pts = [P(q) for q in ANCH_ROUTE]
        for a, b in zip(pts, pts[1:]): dash(d, a, b, RED_, z(3))
        arrow(pts[-2], pts[-1], RED_, z(3), z(12))
        label((1500, 150), "闽江下游 · 往江口", BROWN, "r"); label((1330, 470), "法舰陆续驶入", RED)
    elif stage == "fr":
        zone("frg", RED_); zone("frc", RED_)
        label((640, 960), "法舰：炮舰、杆雷艇", RED, "m"); label((1300, 470), "法舰：巡洋舰", RED)
    elif stage == "cn":
        zone("cn", CN_); zone("cn3", CN_)
        label((250, 135), "福建船政水师主力", (34, 56, 92), "m"); label((1290, 905), "振威、济安、飞云", (34, 56, 92))
    elif stage == "terrain":
        label((650, 255), "马尾船政"); label((890, 640), "罗星塔")
    elif stage == "custom":
        x, y = P(ANCH_PTS["custom"]); rr = 52 * r
        d.ellipse((x - rr, y - rr, x + rr, y + rr), outline=RED_, width=z(3))
        label((1150, 990), "杆雷艇事先藏身处（据罗瓦尔）", RED)
    elif stage == "fire":
        for a, b in (((640, 790), (470, 470)), ((610, 760), (380, 440)), ((700, 780), (520, 330)),
                     ((1110, 650), (1300, 640)), ((1000, 760), (1170, 760)), ((1080, 620), (760, 560))):
            arrow(P(a), P(b), RED_, z(2), z(8))
        label((900, 830), "开火", RED, "m")
    elif stage == "yangwu":
        x, y = P(ANCH_PTS["yangwu"]); rr = 50 * r
        d.ellipse((x - rr, y - rr, x + rr, y + rr), outline=RED_, width=z(3))
        for a in ("t46", "t45"):
            ax, ay = P(ANCH_PTS[a]); arrow((ax, ay), (x + (ax - x) * 0.18, y + (ay - y) * 0.18), RED_, z(3), z(11))
        label((610, 500), "扬武（旗舰）", RED); label((380, 880), "法军杆雷艇", RED, "r")
    elif stage == "hit":
        hatch = Image.new("L", (W, H), 0); ImageDraw.Draw(hatch).polygon([P(q) for q in ANCH_ZONES["cn"]], fill=70)
        red = Image.new("RGBA", (W, H), (190, 40, 28, 0)); red.putalpha(hatch); im = Image.alpha_composite(red, im)
    return im

def excerpt_card(page, box, zh, w=430):
    """原文放大卡：页面原图中的一段，下方配中文译文。"""
    crop = page.crop(box).convert("RGB"); cw = z(w) - z(36)
    crop = crop.resize((cw, round(crop.height * cw / crop.width)), Image.LANCZOS)
    tmp = paper(z(w), z(600)); d = ImageDraw.Draw(tmp)
    tmp.paste(crop, (z(18), z(16))); y = z(16) + crop.height + z(10)
    d.line((z(18), y, z(w) - z(18), y), fill=RED + (255,), width=z(1))
    y = para(d, z(18), y + z(8), zh, 15, z(w) - z(36), INK)
    return tmp.crop((0, 0, tmp.width, y + z(14))).convert("RGBA")

def map_xy(key, r):
    """MAP_PTS 中地名在 04 镜地图纸片内的坐标（与 on_paper 内图对齐：左 z(12)、上 z(10)）。"""
    return z(12) + (MAP_PTS[key][0] - MAP_CROP[0]) * r, z(10) + (MAP_PTS[key][1] - MAP_CROP[1]) * r

def map_marks(pw, ph, r):
    """04 镜地图上的原制标注层，坐标与 on_paper 的内图对齐（左 z(12)、上 z(10)）。"""
    im = Image.new("RGBA", (pw, ph), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    P = lambda key: map_xy(key, r)
    tj, fz, bq = P("tj"), P("fz"), P("bq")
    dash(d, tj, bq, (150, 44, 32, 255), z(2))
    rx, ry, n = 300 * r, 220 * r, 36                                    # 北圻：虚线椭圆示区域，不示边界
    pts = [(bq[0] + rx * c, bq[1] + ry * s) for c, s in
           ((math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n)) for i in range(n + 1))]
    for i in range(0, n, 2): d.line(pts[i] + pts[i + 1], fill=(150, 44, 32, 255), width=z(2))
    for p in (tj, fz):
        d.ellipse((p[0] - z(7), p[1] - z(7), p[0] + z(7), p[1] + z(7)), fill=(156, 38, 28, 255), outline=(250, 244, 230, 255), width=z(2))
    def label(xy, text, size=16, anchor="lm", fill=INK):
        bb = d.textbbox(xy, text, font=F(size), anchor=anchor)
        d.rectangle((bb[0] - z(5), bb[1] - z(3), bb[2] + z(5), bb[3] + z(3)), fill=(244, 238, 222, 235), outline=(150, 120, 86, 255))
        d.text(xy, text, font=F(size), fill=fill + (255,), anchor=anchor)
    label((tj[0] + z(20), tj[1]), "天津")
    label((fz[0] - z(20), fz[1]), "福州·马尾", anchor="rm")
    label((bq[0], bq[1] + ry + z(14)), "北圻（越南北部）", anchor="mt")
    mid = ((tj[0] + bq[0]) / 2, (tj[1] + bq[1]) / 2)
    label((mid[0] - z(10), mid[1]), "议题之一：清军撤出北圻", 14, "rm", BROWN)
    return im

def typed_title():
    """按时间绘制片名。"""
    rows, d0 = [], ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    for text, t0, dt, size, cy in TYPE_ROWS:
        f, pad = serif(size), z(6)
        bb = d0.textbbox((0, 0), text, font=f); size_ = (int(d0.textlength(text, font=f)) + 2 * pad + z(2), bb[3] + 2 * pad)
        ims = []
        for i in range(len(text)):                 # 每个前缀单独画一张：画面上永远只有已打出的字
            im = Image.new("RGBA", size_, (0, 0, 0, 0)); d = ImageDraw.Draw(im)
            d.text((pad + z(2), pad + z(2)), text[:i + 1], font=f, fill=(0, 0, 0, 200))       # 阴影向右下
            d.text((pad, pad), text[:i + 1], font=f, fill=(242, 230, 204, 255)); ims.append(im)
        rows.append((ims, t0, dt, (int((W - size_[0]) / 2), int(H * cy - size_[1] / 2))))
    return Typed(rows, TYPE_END)

@lru_cache(None)
def opening():
    """开场素材：三段推移源图（已调色）、碑照收尾画面与落桌照片卡。"""
    p_img, _ = get("panorama"); b_img, _ = get("10"); s_img, _ = get("01")
    blank = Image.new("RGB", (W, H), (10, 8, 6))
    pano = tone(p_img) if p_img else blank
    brun = tone(b_img.crop((600, 420, 3390, 2170))) if b_img else blank           # 只取版画画心，不含书页与图注
    stele = tone(s_img.crop((430, 380, 2080, 3000))) if s_img else blank          # 碑面：碑额至碑身
    pans = (Pan(pano, 0.6, 4.8, (1.0, 0.26, 0.5), (0.92, 0.48, 0.5), fin=0.8),
            Pan(brun, 4.2, 8.4, (0.85, 0.5, 0.55), (0.70, 0.56, 0.5)),
            Pan(stele, 7.8, 11.0, (0.34, 0.5, 0.22), (0.30, 0.5, 0.36), stop=10.0))     # 10 秒前停稳，再划红线
    final = pans[2].frame(1.0); comp(final, vignette(), 0, 0)
    glow = glow_layer(final, GLOW_BOX)                                          # 碑上“馬江黯默”一列
    Glow(*glow, 0, 1).draw(final, (1.0, 1.0))
    x, y, w, h = (z(v) for v in CARD01)
    cardim = ImageOps.expand(final.convert("RGB").resize((w, h), Image.LANCZOS), z(8), fill=(238, 232, 216)).convert("RGBA")
    return pans, glow, final, cardim, (x, y, w, h)

def text_card(s, chn):
    def draw(dr, w, h):
        dr.text((z(40), z(28)), chn or "铁与忠魂", font=F(20), fill=BROWN)
        dr.line((z(40), z(62), w - z(40), z(62)), fill=BROWN, width=z(2))
        para(dr, z(40), z(90), s["title"], 32, w - z(80))
    return sheet(draw)

def chapter_piece(chn, title):
    def draw(d, w, h):
        d.text((w // 2, z(76)), chn or "铁与忠魂", font=F(44), fill=INK, anchor="mm")
        d.line((z(60), z(126), w - z(60), z(126)), fill=BROWN, width=z(2))
        para(d, z(60), z(150), title, 26, w - z(120), INK, center=True)
    return sheet(draw, 640, 300)

def centered(img, frac):
    """旗帜、信笺等整幅放在暗底中央（不裁切），高为画高的 frac，带一层柔和投影；中心略高，避开字幕区。"""
    fr = Image.new("RGBA", (W, H), (8, 8, 10, 255)); h = int(H * frac); w = int(img.width * h / img.height)
    im = img.convert("RGBA").resize((w, h), Image.LANCZOS); cy = min(H * 0.42, SUBY - h / 2 - z(8))
    shadow(fr, im, W / 2 + z(8), cy + z(10), z(14), 0.6); comp(fr, im, (W - w) // 2, int(cy - h / 2))
    return fr

def timeline():
    im = Image.new("RGBA", (W, H), (8, 8, 10, 255)); d = ImageDraw.Draw(im); y, cx = int(H * 0.47), W // 2
    d.line((z(110), y, W - z(110), y), fill=(150, 128, 96, 255), width=z(2))
    d.ellipse((cx - z(9), y - z(9), cx + z(9), y + z(9)), fill=(222, 186, 120, 255))
    d.text((cx, y - z(24)), "1949.4.23", font=F(44), fill=(240, 228, 204, 255), anchor="ms")
    d.text((cx, y + z(28)), "华东军区海军成立", font=F(30), fill=(240, 228, 204, 255), anchor="ma")
    d.text((cx, y + z(76)), "江苏泰州白马庙", font=F(22), fill=(200, 176, 138, 255), anchor="ma")
    return im

def end_card():
    """片尾两层：片名与纪念语；借物表不上屏，完整出处见随片清单。"""
    out = []
    for rows, y0, size, color in ((END_CREDIT, 0.36, 30, (238, 230, 212, 255)), ((END_NOTE,), 0.60, 34, (214, 190, 150, 255))):
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(im); f = serif(size); y = int(H * y0)
        for r in rows:
            d.text(((W - d.textlength(r, font=f)) / 2, y), r, font=f, fill=color); y += z(size) + z(22)
        out.append(im)
    return out

# ---------- 逐镜编排 ----------

def plan(s, chn, T0):
    """返回该镜的 Scene。T0 为第一张主纸片入场时刻（章卡镜在章卡之后）。坐标用 z() 半像素单位。"""
    no, d = s["no"], s["b"] - s["a"]
    at = lambda t: min(max(warp(s["sync"], t - s.get("a0", s["a"])), 0.0), d)   # 原脚本秒数映射到公开版镜头
    def say(phrase, t, lead=0.0, end=False):    # 按旁白字句定时（纸片提前 lead 秒起滑），无此句时退回脚本时刻
        x = said(s["sync"], phrase, end)
        return at(t) if x is None else min(max(x - lead, 0.0), d)
    img, meta = get(no)
    sc = Scene(desk())
    use = lambda m: m and sc.srcs.append(m)
    MAINW, MAINH, CX, CY = z(760), z(380), z(480), z(208)   # 单张主图落点
    if no == "01":
        # 开场：船政全景横移 → 海战版画缓推 → 碑额下摇、暗红线划过碑身 → 碑照缩成照片落到桌面左上角。
        pans, glow, final, cardim, rect = opening()
        sc.bg, sc.desk = Image.new("RGBA", (W, H), (10, 8, 6, 255)), False
        sc.pieces += list(pans) + [Piece(vignette(), (W / 2, H / 2), 0.0, 11.0, fin=0.0, fout=0.0, full=True),
                                   Glow(*glow, 10.1, 11.0, dur=0.8), Piece(desk(), (W / 2, H / 2), 11.0, fin=0.0, full=True),
                                   Shrink(final, cardim, rect, 11.0)]
        sc.pieces.append(typed_title())
        for k in ("panorama", "10", "01"): use("｜".join(SRC[k][1:]))

        sc.corner("福州船政局全景｜1867–1871", 1.2, 4.8)
        sc.corner("1899 年刊版画", 4.8, 8.4)
        sc.corner("特建马江昭忠祠碑｜2016 今景", 8.4, 11.0)
        return sc
    if no == "25":
        sc.bg, sc.desk = full_photo(img), False; use(meta)
        sc.corner("特建马江昭忠祠碑｜2016 今景", 0.5)
        return sc
    if no == "02":
        *_, cardim, (x, y, w, h) = opening()
        stele = sc.add(cardim, (x + w / 2, y + h / 2), -1.0)          # 开场落桌的碑照，开镜时已在桌上
        sc.lab(stele, ["昭忠祠碑｜2016 今景"], align="l"); sc.tags[-1].t0 = 0.3
        if img: img = img.crop((0, 0, img.width // 2, img.height))
        p = sc.add(card(img, z(390), z(385), "战前闽江"), (z(560), z(210)), T0, FROM_R); use(meta)
        sc.lab(p, ["闽江｜约 1870–1871 年摄"])
        return sc
    if no == "03":
        p = sc.add(card(img, MAINW, MAINH, "马尾昭忠祠正门"), (z(470), z(205)), T0, FROM_L); use(meta)
        sc.lab(p, ["马尾昭忠祠正门｜2016 今景"], until=say("七百九十六", 30, 0.6))
        pc = sc.add(sheet(_796, 420, 280), (z(640), z(275)), say("七百九十六", 30, 0.6), FROM_R); use("原制祀名卡")   # 片名已在开场打出
        red = Image.new("RGBA", (W, H), (0, 0, 0, 0)); x0, y0, x1, _ = pc.rect   # 念到“不是全部牺牲”时 796 由黑转红
        ImageDraw.Draw(red).text(((x0 + x1) / 2, y0 + z(30)), "796", font=F(96), fill=RED + (255,), anchor="ma")
        sc.full(red, say("不是全部牺牲", 36, 0.2), fin=0.5)
        return sc
    if no == "04":
        # 约 00:44 真实地图落桌并显出标注；约 00:52 条约字卡落在地图旁。
        m_img, m_meta = get("map1933")
        crop = m_img.crop(MAP_CROP) if m_img else None
        pm = sc.add(on_paper(crop, z(520), z(400), "1933 年分省地图"), (z(330), z(212)), T0, FROM_B); use(m_meta)
        if crop:
            r = (pm.im.width - z(24)) / crop.width
            sc.tags.append(Tag("地图标注：天津、福州·马尾、北圻（本片所加）", map_marks(pm.im.width, pm.im.height, r),
                               pm.rect[:2], T0 + SLIDE + 0.2))
            use("原制地图标注")
            pin, tp = pin_sprite(), say("一八八四年五月", 52, 0.3)    # 讲到 1884 年 5 月时，北圻、福州、天津依次按上图钉
            if pin:
                (x0, y0), keys = pm.rect[:2], ("bq", "fz", "tj")
                sc.pieces.append(Pins(*pin, [(x0 + map_xy(k, r)[0], y0 + map_xy(k, r)[1], tp + 0.35 * i) for i, k in enumerate(keys)]))
                use("图钉：Codex CLI 内置图像生成（2026-12-09），见 sources.json")
        sc.lab(pm, ["1933 年《中华民国分省新图》作底图"], align="l")
        sc.add(note([("1884 年 5 月 11 日｜天津", 22, INK), ("中法简明条约", 28, INK)], 340, 130),
               (z(760), z(215)), max(T0 + 1.5, say("天津议定", 52, 0.3)), FROM_R); use("原制条约字卡")
        return sc
    if no == "05":
        z_img, z_meta = get("zuo"); p_img, p_meta = get("panorama")
        # 全景压在两张肖像下半部，人像面部仍露在上方
        pz = sc.add(card(z_img, z(300), z(280), "左宗棠"), (z(285), z(160)), T0, FROM_L)
        ps = sc.add(card(img, z(300), z(280), "沈葆桢"), (z(640), z(165)), d*.37, FROM_R)
        pp = sc.add(card(p_img, z(800), z(230), "福建船政三联全景"), (CX, z(305)), d*.68, FROM_B)
        for m in (z_meta, meta, p_meta): use(m)
        sc.lab(pz, ["左宗棠｜1875 年摄于兰州"], align="l", until=16.0)
        sc.lab(ps, ["沈葆桢｜清代画像"], align="l", until=16.0)
        sc.lab(pp, ["福州船政局三联全景｜1867–1871"])
        return sc
    if no in ANCH:
        # 锚地图贯穿 08–12：08 镜落桌，之后几镜开场已在桌上；标注按旁白逐步加上，已加的留到 12 镜
        m_img, m_meta = get("08")
        mp = on_paper(m_img, z(712), z(445))
        pm = sc.add(mp, (CX, z(226)), T0 if no == "08" else -1.0, FROM_B); use(m_meta)
        r = (pm.im.width - z(24)) / m_img.width; ox, oy = pm.rect[0] + z(12), pm.rect[1] + z(10)
        mine = 0
        for sno, key, tf, stage in ANCH_STAGES:
            if ANCH.index(sno) < ANCH.index(no): sc.full(anchor_layer(stage, ox, oy, r), -1.0)
            elif sno == no: sc.full(anchor_layer(stage, ox, oy, r), max(T0 + 0.8 if no == "08" else 0.2, say(key, tf, 0.2)), fin=0.4); mine += 1
        if no == "08":
            sc.corner("《海军年鉴》1887 年刊战图｜战前锚泊位置", T0 + SLIDE)
            sc.add(note([("清廷：严令不得先行开火", 20, INK)], 300, 60, center=True), (z(205), z(395)), say("严令", 147.0, 0.3), FROM_L, t1=d - 0.1)
        elif no == "09":
            l_img, l_meta = get("09"); ta, tb = say("地形", 159.0, 0.3), say("但法方", 170.5, 0.3)
            if l_img:
                ca = sc.add(excerpt_card(l_img, *LOIR_A), (z(705), z(150)), ta, FROM_R, t1=tb); sc.lab(ca, ["罗瓦尔《孤拔舰队》1886 年第 120 页"])
                cb = sc.add(excerpt_card(l_img, *LOIR_B), (z(705), z(130)), tb, FROM_R, t1=d - 0.1); sc.lab(cb, ["罗瓦尔《孤拔舰队》1886 年第 120 页"])
                use(l_meta)
        elif no == "11":
            g_img, g_meta = get("graphic")
            if g_img:
                q = sc.add(card(g_img, z(300), z(210)), (z(205), z(345)), say("起火", 206.0, 0.3), FROM_L, t1=d - 0.1)
                use(g_meta); sc.lab(q, ["英国《画报》1884 年刊战况版画"], align="l")
        if no != "12":
            sc.keep = True                                  # 08–11 镜尾不收桌，地图与标注接到下一镜
            return sc
    if no == "12":
        q = sc.add(card(get("graphic")[0], z(530), z(345)), (z(340), z(195)), T0, FROM_L)
        sc.lab(q, ["英国《画报》｜1884 年战况版画"], align="l")
        sc.add(note([("福星管带　陈英", 26, INK), ("据张佩纶战后奏报", 17, BROWN), ("酣战不退", 32, RED)], 300, 180, center=True),
               (z(730), z(208)), say("张佩纶", 234, 0.25), FROM_R)
        return sc
    if no == "13":
        sc.add(sheet(_flow, 820), (CX, z(215)), T0, FROM_B); use("原制流程字卡")
        return sc
    if no == "14":
        y_img, y_meta = get("sailors")
        p = sc.add(card(y_img, z(470), z(360), "扬武号水兵"), (z(300), z(210)), T0, FROM_L); use(y_meta)
        sc.lab(p, ["扬武号水兵｜1884 年前摄"], align="l")
        sc.add(note([("忠勇之外", 27, INK), ("怎样把个人的勇敢，变成舰队的战力？", 18, BROWN)], 330, 150),
               (z(690), z(260)), max(T0 + 1.0, say("可是只讲忠勇", 280, 0.3)), FROM_R)
        return sc
    if no == "15":
        l_img, l_meta = get("lynx")
        pa = sc.add(card(img, z(430), z(290), "伏波号"), (z(245), z(170)), T0, FROM_L)
        pb = sc.add(card(l_img, z(430), z(290), "野猫号"), (z(715), z(170)), T0 + 0.6, FROM_R)
        sc.add(note([("舰体｜防护｜火炮装填｜轮机位置", 22, INK)], 470, 66, center=True),
               (CX, z(372)), max(T0 + 2.0, say("舰体", 296, 0.3)), FROM_B)
        use(meta); use(l_meta); use("原制核对清单")
        sc.lab(pa, ["清方｜伏波号"], align="l")
        sc.lab(pb, ["法方｜野猫号"], align="l")
        return sc
    if no == "16":
        # 念到各职位时，采用开放图像或剪影
        pr = sc.add(sheet(_roles), (CX, z(215)), T0, FROM_B); use("原制字卡")
        crops = {"zzd": (0.16, 0.08, 0.84, 0.86), "zpl": (0.0, 0.0, 1.0, 0.62), "hrz": (0.0, 0.0, 1.0, 0.84)}
        for i, (title, name, key) in enumerate(ROLES):
            if key:
                im, m = get(key)
                if im is None: continue
                l, t, r, b = crops[key]; im = im.crop((int(im.width * l), int(im.height * t), int(im.width * r), int(im.height * b)))
            else:                                       # 未采用肖像的职官使用剪影
                im, m = get("who")
                if im is None: continue
                im = ink_print(im, (0.32, 0.08, 0.70, 0.58))
            c, (w, h) = role_slot(i, pr.rect)
            ci = card(im, w - z(6), h - z(6), border=z(4), cap=4.0)
            if not key:                                 # 剪影卡底部批注
                d_ = ImageDraw.Draw(ci); f_ = F(10); y_ = ci.height - z(16)
                d_.rectangle((z(4), y_ - z(3), ci.width - z(4), ci.height - z(4)), fill=(234, 223, 198, 235))
                d_.text((ci.width / 2, y_ + z(4)), "未找到确切史料图片", font=f_, fill=BROWN + (255,), anchor="mm")
            sc.add(ci, c, max(T0 + 1.0, say(title, 263, 0.25)), FROM_B); use(m)
        return sc
    if no == "18":
        t_img, t_meta = get("treaty")
        p = sc.add(card(t_img, z(400), MAINH, "中法新约英译"), (CX, CY), T0, FROM_R); use(t_meta)
        sc.lab(p, ["中法新约英译｜FRUS 1885 刊本第 371 页", "1885 年 6 月 9 日｜天津签署"], where="side")
        return sc
    if no == "19":
        lines = "船政档案｜看工业与人才\n\n昭忠祠碑文｜读纪念与牺牲"
        sc.add(sheet(lambda dr, w, h: para(dr, z(45), z(80), lines, 29, w - z(90), INK)), (CX, z(215)), T0, FROM_B)
        use("原制研读卡")
        return sc
    if no == "20":
        p_img, p_meta = get("panorama")
        pp = sc.add(card(p_img, z(880), z(270), "福建船政三联全景"), (CX, z(160)), T0, FROM_L)
        t = d * .4
        pj = sc.add(card(img, z(560), z(330), "江南造船长兴岛基地"), (z(560), z(245)), t, FROM_R)
        use(p_meta); use(meta)
        sc.lab(pp, ["福州船政局三联全景｜1867–1871"], until=t)
        sc.lab(pj, ["江南造船长兴岛基地｜2022 年摄"])
        return sc
    if no == "21":
        tn = say("第三，是决策", 456, 0.3)
        drop(sc, use, "sailors", (z(292), z(200)), T0, FROM_L, "扬武号水兵｜1884 年前", "l", size=(475,320), until=tn)
        for i, (key, label) in enumerate([("统一的指挥","指挥"),("清楚的权责","权责"),("整体协同","协同")]):
            sc.add(note([(label, 26, RED), (key, 18, INK)], 230, 106, center=True),
                   (z(698), z(90+124*i)), min(tn-1,say(key,449+i,0.5)), FROM_R,t1=tn)
        p=sc.add(card(get("08")[0],z(680),z(355)),(CX,z(200)),tn,FROM_B)
        sc.lab(p, ["马江锚地｜1887 年刊战图"])
        q = "一支舰队要几道命令才能出港？"
        q0, q1 = say("一支舰队", 466, 0.2), say("出港", 469, end=True)
        if q1 - q0 < 2: q1 = min(d, q0 + 2); q0 = max(0.0, q1 - 2)
        quote = lambda dr, w, h: para(dr, z(30), z(50), f"“{q}”", 30, w - z(60), INK, center=True)
        sc.add(sheet(quote, 600, 200), (CX, z(300)), q0, FROM_R, t1=q1); use("原制设问卡")
        return sc
    if no == "23":
        sc.bg, sc.desk = full_photo(img), False; use(meta)
        sc.corner("两役合祀：甲申 1884 马江 · 甲午 1894｜2016 今景", T0 + 0.3)
        return sc
    if no == "24":
        sc.bg, sc.desk = timeline(), False
        sc.full(full_photo(img),d*0.64,fin=0.6)
        sc.corner("舾装期山东舰｜2019 年摄", d*0.64+0.4)
        return sc
    if no == "26":
        sc.bg, sc.desk = Image.new("RGBA", (W, H), (10, 8, 6, 255)), False
        names, memo = end_card()
        sc.full(names, 0.0, 7.2, fin=0.6, fout=0.6); sc.full(memo, 2.2, 7.2, fin=0.8, fout=0.6)
        use("原制片尾")   # 借物表不上屏，见本清单与署名文档
        return sc
    if no == "22":
        p = sc.add(card(img, MAINW, MAINH, SRC[no][1]), (CX, CY), T0, FROM_B); use(meta)
        t1, t2, tx = say("一个公式", 491.0, 0.3), say("一张图纸", 492.6, 0.3), say("船政学堂", 505.0, 0.3)
        sc.lab(p, ["民国时期手抄教材｜2016 年拍摄"], until=t1)
        f_img, f_meta = get("fourier"); w_img, w_meta = get("dnafig")
        if w_img: w_img = trim(w_img); w_img = w_img.crop((0, 0, w_img.width, int(w_img.height * 0.56)))   # 取图 1、图 2（双螺旋）
        pf = sc.add(card(f_img, z(300), z(400), "傅里叶《热的解析理论》"), (z(185), z(210)), t1, FROM_L, t1=tx)
        pd = sc.add(card(w_img, z(380), z(300), "DNA 双螺旋图稿"), (z(505), z(195)), t2, FROM_R, t1=tx)
        use(f_meta); use(w_meta)
        sc.lab(pf, ["傅里叶《热的解析理论》｜1822 年"], align="l")
        tp = say("一支军队", 501.0, 0.3)
        sc.lab(pd, ["沃森、克里克 DNA 论文图稿｜1953 年"], align="l", until=tp)
        sc.add(note([("学以致用",24, RED),("公式　图纸　训练",17,INK)],222,120,center=True),
               (z(808),z(205)),say("一次训练",494,0.3),FROM_R,t1=tx)
        # 和公式、图稿并列。海报只在这一张说明卡上短暂出现。
        def placard(d, w, h):
            x = z(225 if ARGS.poster else 38)
            for label, y, fs, ink in [
                ("树立社会主义荣辱观宣传画     /     2006",36,14,BROWN),
                ("以崇尚科学为荣",75,27,RED), ("以愚昧无知为耻",112,27,INK),
                ("飞行员、焊工和操作台前的技术人员，",167,16,INK),
                ("在画中共同撑起了飞机的升空。",194,16,INK),
                ("张卫齐 作    ·    中国人民解放军总政治部 发",245,14,BROWN),
                ("《解放军报》 2006 年 7 月 4 日",271,14,BROWN)]:
                d.text((x,z(y)),label,font=F(fs),fill=ink)
            d.line((x,z(231),w-z(28),z(231)),fill=BROWN,width=z(1))
        panel = sheet(placard,570 if ARGS.poster else 390,324)
        if ARGS.poster:
            art = load(ARGS.poster)
            art.thumbnail((z(178),z(268)),Image.Resampling.LANCZOS)
            panel.paste(art,(z(113)-art.width//2,z(162)-art.height//2))
        sc.add(panel,(CX,z(212)),tp,FROM_B,t1=min(tp+5.5,tx))
        drop(sc,use,"06",(z(287),z(202)),tx,FROM_L,"船政铁厂｜约 1871 年","l",size=(480,345))
        sc.add(note([("从课堂到船台",28,INK),("算学　造船　驾驶",19,RED)],310,145,center=True),
               (z(706),z(216)),tx+1,FROM_R)
        return sc
    if no == "06":
        drop(sc,use,"06",(z(315),z(182)),T0,FROM_L,"福州船政局铁厂｜约 1871 年","l",size=(515,300),until=d*.59)
        drop(sc,use,"giquel",(z(715),z(195)),max(T0+.6,say("法国监督",98,.6)),FROM_R,"日意格｜1884 年法国画报",size=(225,306),until=d*.59)
        sc.add(note([("算学　　造船　　驾驶",24,INK)],420,78,center=True),(z(365),z(380)),T0+1,FROM_B,t1=d*.59)
        drop(sc,use,"panorama",(CX,z(170)),d*.59,FROM_L,"船政全景｜1867—1871","l",size=(825,270))
        sc.add(note([("木壳船　→　铁胁木壳船",24,INK)],420,84,center=True),(CX,z(369)),d*.72,FROM_B)
        return sc
    if no == "07":
        tc = min(d-2,say("谁来下命令",132,1))
        drop(sc,use,"07",(z(330),z(210)),T0,FROM_L,"伏波号｜船政自造","l",size=(495,310))
        drop(sc,use,"drill",(z(706),z(204)),say("训练和编组",121,1),FROM_R,"扬武舰水兵帆桁操演",size=(290,310))
        sc.add(note([("材料与动力",21,INK),("训练与编组",21,INK)],225,116,center=True),(z(695),z(175)),d*.35,FROM_R,t1=d*.65)
        w_img, w_meta = get("who")
        if w_img:
            sheet_ = paper(z(300), z(380)); g_ = ImageOps.grayscale(w_img.convert("RGB"))
            g_ = g_.crop((int(g_.width * 0.30), int(g_.height * 0.08), int(g_.width * 0.70), int(g_.height * 0.93)))   # 整个剪影连问号
            k = min((sheet_.width - z(40)) / g_.width, (sheet_.height - z(40)) / g_.height)
            ink = ImageOps.invert(g_.resize((round(g_.width * k), round(g_.height * k)), Image.LANCZOS))            # 黑处作墨，纸纹不变
            sheet_.paste((48, 36, 26), ((sheet_.width - ink.width) // 2, (sheet_.height - ink.height) // 2), ink)
            sc.add(sheet_.convert("RGBA"), (CX, z(220)), tc, FROM_B); use(w_meta)
        return sc
    # 其余单图桌面镜：一张主图 + 必要短签
    LABEL = {
        "08": (["1887 年刊战图｜战前锚泊位置"], "under"),
        "09": (["Loir《孤拔舰队》第 120 页", "法方记述｜1886 年刊"], "side"),
        "10": (["1899 年刊版画"], "under"),
        "17": (["《The French at Foochow》题名页", "1884 年刊"], "side"),
    }
    if no in SRC:
        title = SRC[no][1]
        im = on_paper(img, MAINW, MAINH, title) if no == "08" else card(img, z(400) if no in ("09", "17") else MAINW, MAINH, title)
        p = sc.add(im, (CX, CY), T0, (FROM_L, FROM_R, FROM_B)[int(no) % 3]); use(meta)
        texts, where = LABEL.get(no, ([title], "under"))
        sc.lab(p, texts, where=where)
    else:
        sc.add(text_card(s, chn), (CX, z(215)), T0, FROM_B); use("原制字卡")
    return sc

def sub_img(c):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(im); f = F(24)
    text = c.strip().rstrip("。，；、")
    lines = fit(d, text, f, W - z(80))
    if len(lines) > 1:
        alt = fit(d, text, f, d.textlength(text, font=f) / len(lines) + z(30))
        if len(alt) == len(lines): lines = alt
    lh, top = z(31), SUBY
    y = top + max(0, (H - top - lh * len(lines)) // 2)
    for l in lines:
        w = d.textlength(l, font=f); x = (W - w) / 2
        d.rounded_rectangle((x - z(12), y - z(2), x + w + z(12), y + z(29)), z(6), fill=(0, 0, 0, 115))
        d.text((x, y), l, font=f, fill=(250, 246, 235, 255), stroke_width=z(2), stroke_fill=(10, 8, 6, 255)); y += lh
    bb = im.getbbox() or (0, SUBY, 1, SUBY + 1)
    return im.crop(bb), bb[:2]

def warp(sync,t):
    return t * sync[2]

def narr(s):
    cues = s["cues"]
    return ([c[2] for c in cues], [c[:2] for c in cues],(s["b"]-s["a"])/s["original"])

def said(sync, phrase, end=False):
    """旁白说到 phrase（或说完）的镜内时刻：在所属字幕块内按字位置插值；找不到返回 None。"""
    for c, (n0, n1) in zip(sync[0], sync[1]):
        i = c.find(phrase)
        if i >= 0: return n0 + (n1 - n0) * (i + (len(phrase) if end else 0)) / len(c)
    return None

def build(s, chs):
    """在锁内完成读图与文字绘制，返回可并行逐帧合成的场景。"""
    ch = next((c for c in chs if c["a"] <= s["a"] < c["b"]), None); chn = ch["name"] if ch else ""
    no, d = s["no"], s["b"] - s["a"]
    chap = bool(ch) and abs(ch["a"] - s["a"]) < 1e-6 and no not in NOCHAP
    ce = min(3.5, d * 0.45)
    s = dict(s, sync=narr(s))
    sc = plan(s, chn, ce + 0.05 if chap else FIRST)
    if chap:
        lead = [Piece(chapter_piece(chn, s["title"]), (z(480), z(215)), FIRST, ce, FROM_B)]
        if not sc.desk: lead.insert(0, Piece(desk(), (W / 2, H / 2), 0.0, ce, fin=0.0, fout=0.3, full=True))
        sc.pieces[:0] = lead; sc.srcs.insert(0, "章卡")
    cs, new = s["sync"][:2]
    for k, (c, (t0, t1)) in enumerate(zip(cs, new)):
        sc.subs.append((t0, t1, sub_img(c)))
    return sc

def edges(todo, shots):
    """每镜是否黑场淡入/淡出：桌面镜接桌面镜不过黑，旧纸片镜尾淡出收桌；所渲染片段首尾总是淡入淡出。"""
    idx = {s["no"]: i for i, s in enumerate(shots)}; out = {}
    for j, s in enumerate(todo):
        i, no = idx[s["no"]], s["no"]
        fin = j == 0 or i == 0 or shots[i - 1]["no"] in NODESK_END or no in NODESK_START
        fout = j == len(todo) - 1 or i == len(shots) - 1 or no in NODESK_END or shots[i + 1]["no"] in NODESK_START
        out[no] = (fin, fout)
    return out

def render_shot(s, chs, edge, tmp, stills):
    d, no = s["b"] - s["a"], s["no"]; n = round(d * FPS); fin, fout = edge
    with LOCK:
        sc = build(s, chs)
    sc.clear = sc.desk and not fout and not getattr(sc, "keep", False)
    vf = ([f"fade=t=in:st=0:d={EDGE}"] if fin else []) + ([f"fade=t=out:st={d - EDGE:.3f}:d={EDGE}"] if fout else []) + ["format=yuv420p"]
    seg, log = tmp / f"seg_{no}.mp4", tmp / f"seg_{no}.log"
    cmd = [FF, "-y", "-nostdin", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
           "-framerate", str(FPS), "-i", "-", "-vf", ",".join(vf), "-frames:v", str(n), "-c:v", "libx264",
           "-preset", "veryfast", "-crf", "19", "-threads", "2", "-pix_fmt", "yuv420p", "-an", str(seg)]
    uniq = 0
    with open(log, "wb") as lf:
        pr = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=lf)
        try:
            last, buf = None, None
            for i in range(n):
                k = sc.key(i / FPS, d)
                if k != last: buf = sc.render(k).tobytes(); last = k; uniq += 1
                pr.stdin.write(buf)
            pr.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        except BaseException:
            pr.kill(); pr.wait(); raise                 # 合成出错时结束编码进程，免得占住临时文件
        rc = pr.wait()
    if rc: raise RuntimeError(f"镜 {no} 编码失败（{rc}）：{log.read_text(encoding='utf-8', errors='replace')[-2000:]}")
    papers = [p for p in sc.pieces if isinstance(p, Piece) and not p.full and p.t0 >= 0]
    for p in papers:
        if p.t0 + SLIDE > d - 0.5: print(f"警告：镜 {no} 有纸片 {p.t0:.2f}s 入场，来不及落定就切镜（镜长 {d:.2f}s）", flush=True)
    if stills:
        times = sorted({round(p.t0 + dt, 3) for p in papers for dt in (0.12, 0.35, SLIDE + 0.15)} |
                       ({0.5, 1.5, 1.8, 2.5, 4.0, 6.0, 9.0, 9.9, 10.3, 10.75, 11.3, 11.9} if no == "01" else set()))
        for t in times:
            if t < d: sc.render(sc.key(t, d)).save(stills / f"{no}_{t:05.2f}s.png")
    entries = [f"{p.t0:.2f}–{p.t0 + SLIDE:.2f}s" for p in papers]
    print(f"镜 {no} 完成（{n} 帧，{uniq} 帧需合成｜纸片入场 {'、'.join(entries) or '无'}）", flush=True)
    return seg, sc.srcs, [t.text for t in sc.tags], entries

def main():
    global ARGS,FF
    parser=argparse.ArgumentParser()
    parser.add_argument("--font")
    parser.add_argument("--poster",type=Path,help="第 22 镜引用的宣传画，需自行提供有权使用的本地图像")
    parser.add_argument("--jobs",type=int,default=2)
    parser.add_argument("--preview",type=Path,help="只输出逐镜静帧")
    parser.add_argument("--cache",type=Path,help="缓存目录，仅在输入未变化时复用")
    parser.add_argument("--out",type=Path,default=ROOT.parent/"films/iron.mp4")
    ARGS=parser.parse_args()
    FF=shutil.which("ffmpeg")
    if not FF: raise RuntimeError("需要 FFmpeg")
    chs,shots=json.loads((ROOT/"timeline.json").read_text(encoding="utf-8"))
    ed=edges(shots,shots)
    if ARGS.preview:
        ARGS.preview.mkdir(parents=True,exist_ok=True)
        for s in shots:
            sc=build(s,chs)
            for i,w in enumerate([.36,.76]):
                d=s["b"]-s["a"]
                sc.render(sc.key(d*w,d)).resize((480,270)).save(ARGS.preview/f"{s['no']}-{i}.jpg",quality=92)
        return
    with tempfile.TemporaryDirectory() as tmp:
        cache=ARGS.cache or Path(tmp)
        cache.mkdir(parents=True, exist_ok=True)
        def render(s):
            dest=cache/("seg_"+s["no"]+".mp4")
            if not dest.exists() or s["no"] == "22":
                with tempfile.TemporaryDirectory(dir=cache) as ws:
                    r=render_shot(s,chs,ed[s["no"]],Path(ws),None)
                    os.replace(r[0],dest)
            return dest
        with ThreadPoolExecutor(ARGS.jobs) as pool: parts=list(pool.map(render,shots))
        playlist=cache/"sequence.txt"
        playlist.write_text("".join(f"file '{p.name}'\n" for p in parts),encoding="utf-8")
        ARGS.out.parent.mkdir(parents=True,exist_ok=True)
        run([FF,"-v","error","-y","-f","concat","-safe","1","-i",str(playlist),"-map","0:v:0","-map_metadata","-1","-an","-c:v","copy","-movflags","+faststart",str(ARGS.out)])

if __name__=="__main__": main()
