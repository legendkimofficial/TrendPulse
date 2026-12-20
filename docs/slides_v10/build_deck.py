"""Trend Pulse 1.0 final presentation deck (Korean).

Usage (python-pptx is only for this generator, not the app):  pip install python-pptx
    python docs/slides_v10/build_deck.py docs/TrendPulse_최종발표_1.0.pptx docs/slides_v10/img
Images: screenshots of app_gkg.py --frozen (1440px, device scale 2) and docs/img/dashboard.png (HuffPost).
"""
import sys
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

OUT, IMG = sys.argv[1], sys.argv[2].rstrip("/\\") + "/"
FONT = "맑은 고딕"
MONO = "Consolas"
# palette of the dashboard (web/static/style.css)
PURPLE, PURPLE_INK, PURPLE_SOFT = "6250D6", "4A3AA7", "EEEBFB"
ORANGE, ORANGE_INK, ORANGE_SOFT = "EB6834", "B4451A", "FDEEE7"
AQUA, AQUA_SOFT = "1BAF7A", "E3F6EE"
INK, INK2, MUTED, BORDER, PAGE, WHITE = "141622", "4B5162", "7B8194", "E3E5ED", "F4F5F9", "FFFFFF"
DARK, DARK2, DARK_TEXT, DARK_MUTED = "0E0F14", "1B1D27", "E9EAF0", "A9AEBF"

prs = Presentation()
prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
BLANK = prs.slide_layouts[6]
TOTAL = 13


def rgb(h):
    return RGBColor.from_string(h)


def style_run(run, size, color=INK, bold=False, font=FONT, italic=False):
    f = run.font
    f.size, f.bold, f.italic, f.color.rgb = Pt(size), bold, italic, rgb(color)
    f.name = font
    rpr = run._r.get_or_add_rPr()
    rpr.set("lang", "ko-KR")          # Korean word-unit line breaking in PowerPoint
    rpr.set("altLang", "en-US")
    for tag in ("a:ea", "a:cs"):
        el = rpr.find(qn(tag))
        if el is None:
            el = rpr.makeelement(qn(tag), {})
            rpr.append(el)
        el.set("typeface", FONT if font == MONO else font)


def text(slide, x, y, w, h, parts, size=16, color=INK, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP,
         font=FONT, spacing=None, name=None):
    """parts: str, or list of paragraphs; a paragraph is str or list of (text, {opts}) runs."""
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    if name:
        tb.name = name
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    paras = parts if isinstance(parts, list) else [parts]
    for i, p in enumerate(paras):
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.alignment = align
        if spacing:
            para.space_after = Pt(spacing)
        runs = p if isinstance(p, list) else [(p, {})]
        for t, o in runs:
            r = para.add_run()
            r.text = t
            style_run(r, o.get("size", size), o.get("color", color), o.get("bold", bold), o.get("font", font),
                      o.get("italic", False))
    return tb


def box(slide, x, y, w, h, fill, radius=0.06, line=None, shape=MSO_SHAPE.ROUNDED_RECTANGLE, name=None):
    s = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if name:
        s.name = name
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        s.adjustments[0] = radius
    s.fill.solid()
    s.fill.fore_color.rgb = rgb(fill)
    if line:
        s.line.color.rgb = rgb(line)
        s.line.width = Pt(1)
    else:
        s.line.fill.background()
    s.shadow.inherit = False
    return s


def badge(slide, x, y, label, fill=PURPLE, color=WHITE, d=0.46, size=15):
    c = box(slide, x, y, d, d, fill, shape=MSO_SHAPE.OVAL)
    tf = c.text_frame
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = label
    style_run(r, size, color, True)
    return c


def picture(slide, path, x, y, w=None, h=None, border=BORDER):
    pic = slide.shapes.add_picture(IMG + path, Inches(x), Inches(y), Inches(w) if w else None, Inches(h) if h else None)
    if border:
        pic.line.color.rgb = rgb(border)
        pic.line.width = Pt(0.75)
    return pic


def content_slide(n, kicker, title, notes):
    s = prs.slides.add_slide(BLANK)
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = rgb(WHITE)
    text(s, 0.6, 0.38, 9, 0.3, kicker, size=13, color=PURPLE, bold=True, name="kicker")
    text(s, 0.6, 0.68, 12.1, 0.7, title, size=30, color=INK, bold=True, name="title")
    text(s, 0.6, 7.0, 7, 0.3, "Trend Pulse 1.0  ·  Team cloudnine", size=10, color=MUTED, name="footer")
    text(s, 11.73, 7.0, 1.0, 0.3, f"{n} / {TOTAL}", size=10, color=MUTED, align=PP_ALIGN.RIGHT, name="page")
    s.notes_slide.notes_text_frame.text = notes
    return s


def dark_slide(notes):
    s = prs.slides.add_slide(BLANK)
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = rgb(DARK)
    s.notes_slide.notes_text_frame.text = notes
    return s


def logo(slide, x, y, d=0.7):
    box(slide, x, y, d, d, PURPLE, radius=0.22)
    # pulse line of the app logo: M4 18 h6 l3-8 5 14 3-6 h7 (32-unit box); local origin = (4, 18)
    fb = slide.shapes.build_freeform(0, 0, scale=Inches(d) / 32)
    fb.add_line_segments([(6, 0), (9, -8), (14, 6), (17, 0), (24, 0)], close=False)
    shp = fb.convert_to_shape(Inches(x + d * 4 / 32), Inches(y + d * 18 / 32))
    shp.fill.background()
    shp.line.color.rgb = rgb(WHITE)
    shp.line.width = Pt(2.5 * d / 0.7)


def stat(slide, x, y, w, value, label, color=PURPLE, vsize=40, sub=None):
    text(slide, x, y, w, 0.75, value, size=vsize, color=color, bold=True)
    text(slide, x, y + 0.8, w, 0.6, label, size=14, color=INK2)
    if sub:
        text(slide, x, y + 1.25, w, 0.4, sub, size=11, color=MUTED)


def style_chart(chart, legend=True):
    chart.font.size = Pt(12)
    chart.font.name = FONT
    chart.font.color.rgb = rgb(INK2)
    chart.has_legend = legend
    if legend:
        chart.legend.position = XL_LEGEND_POSITION.TOP
        chart.legend.include_in_layout = False
        chart.legend.font.size = Pt(12)
    va = chart.value_axis
    va.has_major_gridlines = True
    va.major_gridlines.format.line.color.rgb = rgb(BORDER)
    va.format.line.fill.background()
    va.tick_labels.font.size = Pt(11)
    va.tick_labels.font.color.rgb = rgb(MUTED)
    ca = chart.category_axis
    ca.format.line.color.rgb = rgb(BORDER)
    ca.tick_labels.font.size = Pt(12)
    ca.tick_labels.font.color.rgb = rgb(INK2)


# ---------------------------------------------------------------- 1 title
s = dark_slide(
    "안녕하세요, 빅데이터개론 Team cloudnine입니다. 저희 프로젝트 Trend Pulse 1.0을 소개합니다. "
    "Trend Pulse는 미리 정한 키워드 목록 없이 끝없이 들어오는 뉴스 기사 흐름에서 지금 화제인 사건을 찾고, "
    "해외에서 급부상한 사건을 한국 언론이 보도했는지 추정하는 시스템입니다.")
logo(s, 0.8, 0.8, 0.8)
text(s, 0.8, 2.05, 7.3, 1.0, "Trend Pulse 1.0", size=54, color=WHITE, bold=True)
text(s, 0.8, 3.15, 7.0, 1.3, ["키워드 목록 없이 뉴스 흐름에서 화제를 찾고,", "해외 급부상 사건의 한국 보도 공백을 추정한다"],
     size=22, color=DARK_TEXT)
text(s, 0.8, 5.35, 7.0, 0.9, ["빅데이터개론 그룹 프로젝트  ·  Team cloudnine", "github.com/legendkimofficial/TrendPulse"],
     size=14, color=DARK_MUTED, spacing=4)
picture(s, "crop_overview.png", 8.25, 1.15, w=4.5, border="3A3D4C")
text(s, 8.25, 4.75, 4.5, 0.3, "실시간 화면 (고정 스냅샷, 2026-12-01)", size=11, color=DARK_MUTED)

# ---------------------------------------------------------------- 2 problem
s = content_slide(2, "01  문제", "뉴스는 끝나지 않는 스트림이다",
    "GDELT의 영어 기사만 해도 하루 약 16만 건이 들어오고, 하루에 새로 등장하는 인물 이름만 15만 개가 넘습니다. "
    "모든 키워드를 영원히 저장하며 세는 것은 불가능합니다. 그래서 저희는 두 가지 질문을 세웠습니다. "
    "첫째, 메모리를 줄이면서도 지금의 화제를 정확히 찾을 수 있는가. "
    "둘째, 해외에서 갑자기 뜬 사건을 한국 언론은 보도했는가.")
for i, (v, l, sub) in enumerate([("16.3만", "하루 영어 기사 (GDELT GKG)", "2024-10-01 측정"),
                                 ("15.6만", "하루 고유 인물 이름", "기관 10만 · 장소 2.6만"),
                                 ("831만", "61일 재생 실험 기사 수", "2024-09-15 ~ 11-14")]):
    x = 0.6 + i * 4.15
    box(s, x, 1.75, 3.85, 2.05, PAGE)
    stat(s, x + 0.35, 1.95, 3.3, v, l, color=PURPLE if i < 2 else ORANGE, sub=sub)
for i, (q, t, d) in enumerate([("Q1", "메모리를 줄여도 지금의 화제를 찾을 수 있는가?",
                                "점수가 낮은 키를 지우면(θ) 메모리는 얼마나 줄고, 순위는 얼마나 틀어지나"),
                               ("Q2", "해외 급부상 사건을 한국 언론은 보도했는가?",
                                "영어 기사 흐름에서 뜬 사건을 한국어 기사에서 다시 찾는다")]):
    y = 4.25 + i * 1.3
    badge(s, 0.6, y + 0.08, q, fill=PURPLE if i == 0 else ORANGE, d=0.62, size=15)
    text(s, 1.45, y, 11.2, 0.5, t, size=20, bold=True)
    text(s, 1.45, y + 0.5, 11.2, 0.4, d, size=15, color=INK2)

# ---------------------------------------------------------------- 3 method
s = content_slide(3, "02  방법", "교재 4장의 스트림 알고리즘으로 푼다",
    "핵심 도구는 교재 4장의 스트림 알고리즘입니다. 지수 감쇠 윈도우는 기사가 올 때마다 모든 점수를 조금씩 줄이고, "
    "새 기사에 나온 키에 1을 더합니다. 점수가 임계값 θ보다 낮아진 키는 지워서 메모리를 아낍니다. "
    "반감기가 짧은 창과 긴 창을 비교하면 평소보다 갑자기 늘어난 급상승을 찾을 수 있고, "
    "DGIM으로 최근 N건 안의 출현 수를 적은 메모리로 근사했습니다.")
cards = [("감쇠 윈도우", "4.7절", "s ← s·(1−c) + 1", "키워드 목록 없이 최근일수록 크게 센다. 반감기 7일(HuffPost), 72·168·720시간(GKG)", PURPLE),
         ("θ 삭제", "4.7절", "s < θ  →  삭제", "꼬리 키를 지워 메모리를 줄인다. 점수 오차는 θ/(1−θ) 안", ORANGE),
         ("급상승", "감쇠 창 2개", "짧은 창 ÷ 긴 창", "평소 비율보다 갑자기 늘어난 키. 순위보다 먼저 잡는다", AQUA),
         ("DGIM", "4.6절", "최근 N건 중 1의 수", "O(log²N) 비트로 근사. 정확 집계와 오차를 비교", PURPLE_INK)]
for i, (t, sec, f, d, c) in enumerate(cards):
    x = 0.6 + i * 3.1
    box(s, x, 1.75, 2.85, 4.75, PAGE)
    badge(s, x + 0.3, 2.05, str(i + 1), fill=c, d=0.55, size=16)
    text(s, x + 0.3, 2.85, 2.3, 0.5, t, size=22, bold=True)
    text(s, x + 0.3, 3.38, 2.3, 0.3, sec, size=12, color=c, bold=True)
    box(s, x + 0.25, 3.85, 2.35, 0.75, WHITE, line=BORDER)
    text(s, x + 0.35, 3.85, 2.15, 0.75, f, size=14, font=MONO if f.startswith("s") else FONT, color=INK, anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER)
    text(s, x + 0.3, 4.85, 2.3, 1.5, d, size=14, color=INK2)

# ---------------------------------------------------------------- 4 roadmap
s = content_slide(4, "03  발전 과정", "세 단계로 데이터와 질문을 넓혔다",
    "프로젝트는 세 단계로 발전했습니다. 첫째, HuffPost 기사 제목 약 21만 건으로 방법을 검증했습니다. "
    "하지만 단일 매체의 과거 기사이고 2018년 이후 기사가 적다는 한계가 있었습니다. "
    "둘째, 여러 매체의 기사가 시간과 출처와 함께 들어오는 GDELT GKG로 넘어가 2024년 61일, 831만 건을 재생했습니다. "
    "셋째, 같은 엔진을 15분마다 들어오는 실시간 기사에 연결한 것이 이번 1.0입니다.")
steps = [("①", "HuffPost 재생", "v0.1 ~ v0.4", "HuffPost 제목 209,527건\n2012 ~ 2022", "θ 삭제의 오차·메모리\nDGIM · 급상승", "python app.py", PURPLE_SOFT, PURPLE),
         ("②", "GKG 2024 재생", "검증 실험", "GKG 영어 기사 8,313,313건\n61일", "인물·기관·장소 키\n7일 · 72시간 · 30일 창", "app_gkg.py --archive-2024", PURPLE_SOFT, PURPLE),
         ("③", "실시간 GKG", "1.0", "15분마다 영어 + 한국어 기사\n30일 백필 + 갱신", "해외 급부상 사건과\n한국 보도 여부", "app_gkg.py --frozen", ORANGE_SOFT, ORANGE)]
for i, (num, t, v, data, q, cmd, soft, c) in enumerate(steps):
    x = 0.6 + i * 4.2
    box(s, x, 1.75, 3.85, 4.85, soft)
    badge(s, x + 0.3, 2.0, num, fill=c, d=0.6, size=18)
    text(s, x + 1.05, 2.0, 2.6, 0.35, t, size=19, bold=True)
    text(s, x + 1.05, 2.38, 2.6, 0.3, v, size=12, color=c, bold=True)
    text(s, x + 0.3, 3.0, 3.3, 0.3, "데이터", size=12, color=MUTED, bold=True)
    text(s, x + 0.3, 3.3, 3.3, 0.8, data.split("\n"), size=15)
    text(s, x + 0.3, 4.25, 3.3, 0.3, "찾는 것", size=12, color=MUTED, bold=True)
    text(s, x + 0.3, 4.55, 3.3, 0.8, q.split("\n"), size=15)
    box(s, x + 0.25, 5.65, 3.35, 0.6, WHITE, line=BORDER)
    text(s, x + 0.4, 5.65, 3.1, 0.6, cmd, size=12, font=MONO, color=INK2, anchor=MSO_ANCHOR.MIDDLE)
    if i < 2:
        a = s.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(x + 3.92), Inches(3.95), Inches(0.24), Inches(0.38))
        a.fill.solid(); a.fill.fore_color.rgb = rgb(MUTED); a.line.fill.background()

# ---------------------------------------------------------------- 5 huffpost result
s = content_slide(5, "04  결과 ① HuffPost", "θ 삭제로 메모리는 크게 줄고, 순위는 거의 그대로였다",
    "HuffPost 실험 결과입니다. θ를 0.5로 두면 저장하는 키워드가 92.9% 줄었는데, "
    "모든 키워드를 유지한 정확한 계산과 Top 20 구성원이 평균 99.91% 겹쳤습니다. "
    "감쇠 단위를 기사 수에서 날짜로 바꾸자 미리 정한 사례 사건 26개 중 23개가 7일 안에 Top 20에 들어왔습니다. "
    "또 키워드별 오차 상한으로 순서가 바뀔 수 있는 순위만 표시했고, 놓친 역전은 0건이었습니다.")
picture(s, "crop_huff.png", 6.55, 1.7, w=6.2)
for i, (v, l, c) in enumerate([("92.9%", "저장 키워드 감소 (θ = 0.5)", PURPLE),
                               ("99.91%", "정확 계산과 Top 20 구성원 겹침", PURPLE),
                               ("23 / 26", "사례 사건 26개 중 7일 안 Top 20 진입", ORANGE),
                               ("0건", "순위 불확실성 표시에서 놓친 역전", AQUA)]):
    y = 1.7 + i * 1.22
    text(s, 0.6, y, 2.45, 0.7, v, size=32, color=c, bold=True, anchor=MSO_ANCHOR.MIDDLE)
    text(s, 3.05, y, 3.25, 0.7, l, size=14, color=INK2, anchor=MSO_ANCHOR.MIDDLE)
text(s, 0.6, 6.55, 6, 0.35, "자료: experiments/results/summary.md, v03/summary.md", size=11, color=MUTED)

# ---------------------------------------------------------------- 6 GKG 2024
s = content_slide(6, "05  결과 ② GDELT GKG 2024", "831만 건에서도 θ는 꼬리 키만 잘라냈다",
    "GDELT 2024년 61일 재생 결과입니다. 168시간 창에서 θ를 0.5로 두면 저장하는 키가 380만 개에서 143만 개로 62% 줄었고, "
    "θ를 1로 두면 88% 줄었습니다. 평가 시점 180개 모두에서 Top 20은 정확한 계산과 완전히 같았습니다. "
    "상위 키의 점수는 수천에서 수만이라 θ에 걸리지 않기 때문입니다. "
    "사전 등록한 사건 6건의 신규 이슈 포착 결과도 정확한 계산과 θ 0.5가 같았습니다.")
cd = CategoryChartData()
cd.categories = ["정확", "θ 0.1", "θ 0.3", "θ 0.5", "θ 1.0"]
cd.add_series("저장 키 수 (만 개)", (380.3, 276.9, 191.7, 143.1, 44.7))
gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.6), Inches(1.6), Inches(7.4), Inches(5.0), cd)
ch = gf.chart
style_chart(ch, legend=False)
ch.has_title = True
ch.chart_title.text_frame.text = "168시간 창의 평균 저장 키 수 (만 개)"
tr = ch.chart_title.text_frame.paragraphs[0].runs[0]
style_run(tr, 14, INK2, True)
pl = ch.plots[0]
pl.gap_width = 60
pl.has_data_labels = True
pl.data_labels.number_format = '0.0'
pl.data_labels.number_format_is_linked = False
pl.data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
pl.data_labels.font.size = Pt(13)
pl.data_labels.font.bold = True
pl.data_labels.font.color.rgb = rgb(INK)
ser = pl.series[0]
for idx in range(5):
    pt = ser.points[idx]
    pt.format.fill.solid()
    pt.format.fill.fore_color.rgb = rgb(MUTED if idx == 0 else (ORANGE if idx == 3 else PURPLE))
for i, (v, l, c) in enumerate([("−62%", "θ = 0.5 저장 키 (θ = 1.0은 −88%)", ORANGE),
                               ("202 → 92 MB", "감쇠 창 메모리 추정 (θ = 0.5)", PURPLE),
                               ("1.000", "180개 시점 모두 Top 20 겹침", PURPLE),
                               ("6 / 6", "사전 등록 사건: 정확과 θ 0.5의 포착 결과 동일", AQUA)]):
    y = 1.75 + i * 1.2
    text(s, 8.5, y, 4.3, 0.6, v, size=28, color=c, bold=True)
    text(s, 8.5, y + 0.58, 4.3, 0.4, l, size=13, color=INK2)
text(s, 0.6, 6.6, 7.4, 0.35, "자료: docs/GKG_SUBMISSION.md 5.3절 (E1·E2)", size=11, color=MUTED)

# ---------------------------------------------------------------- 7 live pipeline
s = content_slide(7, "06  실시간 시스템", "15분마다 수집해 급부상 사건 카드를 만든다",
    "실시간 시스템의 흐름입니다. 15분마다 GDELT에서 영어 웹 기사와 원문이 한국어인 기사를 받아 필요한 필드만 남깁니다. "
    "감쇠 엔진이 인물, 기관, 장소별 점수를 갱신하고, 갑자기 뜬 키들을 사건으로 묶습니다. "
    "그다음 사건 제목으로 언어 모델이 한국어 검색어를 만들고, Google 뉴스 한국판에서 급부상 전후 기간을 검색해 "
    "한국 보도 여부를 추정합니다. 30일 백필은 44분이 걸렸고, 해외 기사 272만 건과 한국 기사 10만 건을 처리했습니다.")
flow = [("GDELT 수집", "15분 슬롯\n영어 웹 + 한국어 원문", PURPLE),
        ("감쇠 엔진", "인물·기관·장소 키\n반감기 72·168·720시간", PURPLE),
        ("사건 묶기", "급부상 시각 계산\n함께 뜬 키를 묶음", PURPLE),
        ("한국어 검색어", "LLM이 제목으로 생성\n키가 없으면 Wikidata", ORANGE),
        ("한국 보도 판정", "Google 뉴스 한국판\n급부상 1일 전 ~ 7일 뒤", ORANGE)]
for i, (t, d, c) in enumerate(flow):
    x = 0.6 + i * 2.5
    box(s, x, 1.85, 2.2, 2.6, PAGE)
    badge(s, x + 0.25, 2.1, str(i + 1), fill=c, d=0.5, size=15)
    text(s, x + 0.25, 2.8, 1.8, 0.45, t, size=17, bold=True)
    text(s, x + 0.25, 3.3, 1.85, 1.0, d.split("\n"), size=12, color=INK2, spacing=2)
    if i < 4:
        a = s.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(x + 2.24), Inches(3.0), Inches(0.22), Inches(0.32))
        a.fill.solid(); a.fill.fore_color.rgb = rgb(MUTED); a.line.fill.background()
box(s, 0.6, 4.85, 12.1, 1.75, PURPLE_SOFT)
for i, (v, l) in enumerate([("44분", "30일 백필 소요 시간"), ("272만", "해외(en) 기사, 30일"),
                            ("10만", "한국(ko) 기사, 30일"), ("0개", "백필에서 빠진 파일")]):
    x = 0.95 + i * 3.0
    text(s, x, 5.05, 2.8, 0.7, v, size=30, color=PURPLE_INK, bold=True)
    text(s, x, 5.8, 2.8, 0.5, l, size=13, color=INK2)

# ---------------------------------------------------------------- 8 live screen
s = content_slide(8, "07  실시간 화면", "해외에서 뜬 사건과 한국 보도 여부를 한 화면에",
    "실제 화면입니다. 위쪽에는 수집 상태가, 아래에는 한국에서 보도되지 않은 것으로 추정되는 사건 카드가 나옵니다. "
    "카드마다 해외에서 몇 개 매체가 다뤘는지, 한국 보도 판정의 근거가 된 검색어와 검색 결과 수, 근거 기사가 함께 표시됩니다. "
    "제출본에는 재현을 위해 12월 1일 수집 결과를 고정해 넣었습니다.")
picture(s, "crop_overview.png", 0.6, 1.6, h=5.2)
notes8 = [("수집 상태", "15분 슬롯, 누적 기사, 빠진 슬롯", PURPLE),
          ("한국 미보도 탭", "기본은 해외 매체 50곳 이상인 주요 사건", ORANGE),
          ("판정 근거", "LLM 검색어와 Google 뉴스 결과 수", PURPLE),
          ("근거 기사", "대표 기사 5건과 출처, 원문 링크", AQUA)]
for i, (t, d, c) in enumerate(notes8):
    y = 1.65 + i * 1.3
    badge(s, 7.65, y, str(i + 1), fill=c, d=0.48, size=14)
    text(s, 8.3, y - 0.02, 4.4, 0.4, t, size=17, bold=True)
    text(s, 8.3, y + 0.42, 4.4, 0.7, d, size=13, color=INK2)

# ---------------------------------------------------------------- 9 1.0 cards
s = content_slide(9, "08  1.0 개선", "개체 이름 대신 사건을 먼저 보여 준다",
    "1.0에서 고친 점입니다. GKG는 기사 본문에서 인물과 장소를 뽑기 때문에, 급부상한 이름이 사건의 주변 인물인 경우가 많았습니다. "
    "고정 스냅샷 카드 66장 중 43장은 근거 기사 제목 어디에도 카드 이름이 없었습니다. "
    "그래서 카드 맨 위에 사건 제목을 올리고, 같은 사건일 수 있는 카드를 서로 연결했습니다. "
    "예를 들어 같은 사건인데 한쪽은 미보도, 다른 쪽은 보도로 판정이 엇갈린 경우가 이제 화면에 드러납니다. "
    "근거가 한 사이트의 무관한 기사뿐이면 경고를 붙입니다. 판정 규칙과 카드 수는 바꾸지 않았습니다.")
picture(s, "crop_card1.png", 0.6, 1.6, h=5.25)
picture(s, "crop_kilmar.png", 4.3, 1.6, h=4.65)
for i, (v, l, c) in enumerate([("43 / 66", "근거 기사 제목에 카드 이름이 없던 카드", MUTED),
                               ("64 / 66", "사건 제목이 붙은 카드", PURPLE),
                               ("12장", "같은 사건일 수 있는 카드 연결", AQUA),
                               ("1장", "한 사이트의 무관한 근거 경고", ORANGE)]):
    y = 1.7 + i * 1.2
    text(s, 8.15, y, 4.6, 0.6, v, size=28, color=c, bold=True)
    text(s, 8.15, y + 0.58, 4.6, 0.4, l, size=13, color=INK2)
text(s, 4.3, 6.4, 3.6, 0.3, "왼쪽: 사건 제목 · 오른쪽: 근거 경고", size=11, color=MUTED)

# ---------------------------------------------------------------- 10 evaluation
s = content_slide(10, "09  결과 ③ 한국 보도 판정", "자동 판정은 v1에서 v3로 크게 나아졌다",
    "한국 보도 자동 판정의 정확도입니다. 사람이 네이버로 직접 판정한 29건을 정답으로 비교했습니다. "
    "처음의 이름 일치 방식은 실제 보도를 11%만 찾았습니다. 장소와 주제를 쓴 v2는 67%, "
    "LLM이 만든 한국어 검색어로 Google 뉴스를 기간 검색한 v3는 89%까지 올라갔고, 정확도는 83%입니다. "
    "또 해외 매체 50곳 이상이 다룬 주요 사건은 15건 중 13건이 한국에서도 보도됐습니다. 실제 공백은 주로 지역, 연예 뉴스였습니다.")
cd = CategoryChartData()
cd.categories = ["v1 이름 일치", "v2 장소 + 주제", "v3 LLM 검색어 + Google 뉴스"]
cd.add_series("재현율", (11.1, 66.7, 88.9))
cd.add_series("특이도", (90.9, 63.6, 72.7))
cd.add_series("정확도", (41.4, 65.5, 82.8))
gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.6), Inches(1.55), Inches(7.9), Inches(5.1), cd)
ch = gf.chart
style_chart(ch, legend=True)
ch.value_axis.maximum_scale = 100
ch.value_axis.minimum_scale = 0
ch.value_axis.major_unit = 25
pl = ch.plots[0]
pl.gap_width = 70
pl.overlap = -10
pl.has_data_labels = True
pl.data_labels.number_format = '0'
pl.data_labels.number_format_is_linked = False
pl.data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
pl.data_labels.font.size = Pt(12)
pl.data_labels.font.color.rgb = rgb(INK)
for ser, c in zip(pl.series, (ORANGE, MUTED, PURPLE)):
    ser.format.fill.solid()
    ser.format.fill.fore_color.rgb = rgb(c)
box(s, 8.9, 1.65, 3.85, 2.35, ORANGE_SOFT)
text(s, 9.2, 1.85, 3.3, 0.7, "13 / 15", size=34, color=ORANGE_INK, bold=True)
text(s, 9.2, 2.6, 3.3, 1.2, ["주요 해외 사건(매체 50곳 이상)은", "87%가 한국에서도 보도됐다"], size=14, color=INK2)
box(s, 8.9, 4.2, 3.85, 2.35, PAGE)
text(s, 9.2, 4.4, 3.3, 0.7, "5 / 14", size=34, color=INK2, bold=True)
text(s, 9.2, 5.15, 3.3, 1.2, ["나머지 사건은 36%만 보도.", "공백은 주로 지역·연예 뉴스"], size=14, color=INK2)
text(s, 0.6, 6.65, 8, 0.35, "정답: 사람이 판정한 29건(L3h) · 단위 % · 사후 분석 · 자료: docs/LIVE_RESULTS.md", size=11, color=MUTED)

# ---------------------------------------------------------------- 11 lessons & limits
s = content_slide(11, "10  교훈과 한계", "측정 방법이 결론을 바꿨다",
    "가장 큰 교훈은 측정 방법이 결론을 바꾼다는 점입니다. 사전 등록한 v1 측정만 봤다면 "
    "한국이 해외 사건의 93%를 보도하지 않는다는 잘못된 결론을 냈을 것입니다. "
    "사람이 직접 확인해 보니 이것은 실제 공백이 아니라 이름 매칭의 한계였습니다. "
    "한계도 분명합니다. 평가 표본이 29건으로 작고, v2와 v3는 데이터를 본 뒤 만든 사후 규칙입니다. "
    "Google 뉴스 RSS는 비공식 경로라 시점마다 결과가 다를 수 있고, GKG의 개체 추출에도 잡음이 있습니다.")
box(s, 0.6, 1.7, 5.6, 4.9, DARK)
text(s, 1.0, 2.0, 4.8, 0.4, "사전 등록 v1 측정", size=14, color=DARK_MUTED, bold=True)
text(s, 1.0, 2.45, 4.8, 1.0, "93.3%", size=60, color=ORANGE, bold=True)
text(s, 1.0, 3.55, 4.8, 0.5, "\"한국은 해외 사건 대부분을 보도하지 않는다\"", size=15, color=DARK_TEXT)
text(s, 1.0, 4.35, 4.8, 1.9, ["사람 검증 결과: 실제 공백이 아니라", "이름 매칭의 한계 (179건은 한국어 기사에서", "이름 자체를 찾지 못함)",
                             "→ 사전 등록과 사람 검증이 오판을 막았다"], size=14, color=DARK_TEXT, spacing=3)
limits = [("표본이 작다", "사람 판정 29건, 주요 표본의 '미보도'는 2건뿐", ORANGE),
          ("사후 규칙", "v2·v3는 데이터를 본 뒤 정했다. 서비스용 terms-3은 미채점", ORANGE),
          ("외부 검색 의존", "Google 뉴스 RSS는 비공식이며 시점마다 결과가 다르다", PURPLE),
          ("개체 추출 잡음", "GKG 본문 개체는 주변 인물·오추출이 섞인다 (1.0에서 표시로 완화)", PURPLE),
          ("HuffPost 희소 구간", "2018년 이후 하루 약 5건, 근거가 얇다", MUTED)]
for i, (t, d, c) in enumerate(limits):
    y = 1.75 + i * 0.97
    badge(s, 6.65, y + 0.05, "!", fill=c, d=0.42, size=14)
    text(s, 7.25, y, 5.5, 0.4, t, size=16, bold=True)
    text(s, 7.25, y + 0.4, 5.5, 0.45, d, size=13, color=INK2)

# ---------------------------------------------------------------- 12 reproducibility
s = content_slide(12, "11  재현성", "README대로 처음부터 실행하면 같은 결과가 나온다",
    "마지막으로 재현성입니다. 새로 받은 저장소에서 README의 명령 세 줄을 실행하면 됩니다. "
    "전체 테스트 508개 중 505개가 통과하고, 3개는 실시간 원본 데이터가 필요해 건너뜁니다. "
    "저장된 입력만으로 실시간 평가를 다시 채점하면 기록과 완전히 같은 점수가 나오고, "
    "고정 스냅샷 화면은 네트워크와 API 키 없이 열립니다.")
box(s, 0.6, 1.75, 7.2, 3.6, DARK)
code = [("$ python -m venv .venv", DARK_MUTED), ("$ python -m pip install -r requirements.txt", DARK_MUTED), ("", DARK_MUTED),
        ("$ python -m unittest discover -s tests -t .", WHITE), ("  Ran 508 tests ... OK (skipped=3)", "8FE3BF"), ("", DARK_MUTED),
        ("$ python scripts/gkg_eval_v3.py rescore", WHITE), ("  OK: identical to eval_v3_2026-12-01.json", "8FE3BF"), ("", DARK_MUTED),
        ("$ python app_gkg.py --frozen", WHITE), ("  → http://127.0.0.1:5002", "8FE3BF")]
text(s, 0.95, 2.0, 6.6, 4.3, [[(t, {"color": c})] for t, c in code], size=14, font=MONO)
checks = [("테스트 505 / 508 통과", "3개는 실시간 원본 데이터가 필요해 건너뜀"),
          ("평가 재채점 일치", "저장된 검색 결과로 v3 점수를 다시 계산"),
          ("네트워크·API 키 불필요", "고정 스냅샷: 카드 66 · 미보도 추정 15"),
          ("무작위성 시드 고정", "결과 JSON에 명령·입력 해시 기록")]
for i, (t, d) in enumerate(checks):
    y = 1.8 + i * 1.18
    badge(s, 8.25, y + 0.02, "✓", fill=AQUA, d=0.46, size=15)
    text(s, 8.9, y, 3.9, 0.4, t, size=17, bold=True)
    text(s, 8.9, y + 0.42, 3.9, 0.45, d, size=13, color=INK2)

# ---------------------------------------------------------------- 13 closing
s = dark_slide(
    "정리하겠습니다. 첫째, 감쇠 윈도우와 θ 삭제로 메모리를 크게 줄이면서도 화제 순위를 거의 그대로 유지했습니다. "
    "둘째, 같은 엔진을 GDELT 실시간 기사에 연결해 해외 급부상 사건과 한국 보도 여부를 추정했고, 자동 판정 재현율을 89%까지 높였습니다. "
    "셋째, 사전 등록과 사람 검증으로 잘못된 결론을 걸러냈습니다. 코드와 결과는 GitHub 저장소에서 README대로 재현할 수 있습니다. 감사합니다.")
logo(s, 0.8, 0.8, 0.6)
text(s, 0.8, 1.75, 11, 0.8, "정리", size=40, color=WHITE, bold=True)
for i, (v, t) in enumerate([("92.9%↓", "감쇠 윈도우 + θ 삭제: 메모리를 줄여도 화제 순위는 유지 (Top 20 겹침 99.91%)"),
                            ("89%", "실시간 GKG: 해외 급부상 사건의 한국 보도 자동 판정 재현율 (v1 11% → v3)"),
                            ("사전 등록", "사전 등록과 사람 검증으로 '93% 미보도'라는 측정 오류를 걸러냈다")]):
    y = 2.85 + i * 1.05
    text(s, 0.8, y, 2.6, 0.7, v, size=30, color=["9085E9", ORANGE, AQUA][i], bold=True, anchor=MSO_ANCHOR.MIDDLE)
    text(s, 3.5, y, 9.0, 0.7, t, size=17, color=DARK_TEXT, anchor=MSO_ANCHOR.MIDDLE)
text(s, 0.8, 6.2, 8, 0.5, "감사합니다  ·  Team cloudnine", size=22, color=WHITE, bold=True)
text(s, 0.8, 6.75, 8, 0.4, "github.com/legendkimofficial/TrendPulse", size=14, color=DARK_MUTED)

assert len(prs.slides) == TOTAL, len(prs.slides)
prs.save(OUT)
print("saved", OUT)
