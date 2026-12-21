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
    "안녕하세요. "
    "클라우드나인 팀입니다. "
    "해외 매체 157곳이 다룬 사건을 한국어로 검색했더니 결과가 0건이었습니다. "
    "정말 국내 보도가 없었을까요? "
    "저희가 만든 트렌드 펄스로 살펴보겠습니다.")
logo(s, 0.8, 0.8, 0.8)
text(s, 0.8, 2.05, 7.3, 1.0, "Trend Pulse 1.0", size=54, color=WHITE, bold=True)
text(s, 0.8, 3.15, 7.0, 1.3, ["키워드 목록 없이 뉴스 흐름에서 화제를 찾고,", "해외 급부상 사건의 한국 보도 공백까지 추정"],
     size=22, color=DARK_TEXT)
text(s, 0.8, 5.35, 7.0, 0.9, ["빅데이터개론 그룹 프로젝트  ·  Team cloudnine", "github.com/legendkimofficial/TrendPulse"],
     size=14, color=DARK_MUTED, spacing=4)
picture(s, "crop_overview.png", 8.25, 1.15, w=4.5, border="3A3D4C")
text(s, 8.25, 4.75, 4.5, 0.3, "실시간 화면 (고정 스냅샷, 2026-12-01)", size=11, color=DARK_MUTED)

# ---------------------------------------------------------------- 2 problem
s = content_slide(2, "01  문제", "쉬지 않고 쏟아지는 뉴스, 지금 화제는 무엇일까",
    "이 질문에 답하려면 먼저 해외에서 어떤 사건이 화제인지 알아야 합니다. "
    "저희가 분석한 GDELT의 하루치 영어 기사만 16만 건이 넘었습니다. "
    "키워드를 미리 정하지 않고도 적은 메모리로 화제를 찾을 수 있을까요?")
for i, (v, l, sub) in enumerate([("16.3만", "하루 영어 기사 (GDELT GKG)", "2024-10-01 측정"),
                                 ("15.6만", "하루 고유 인물 이름", "기관 10만 · 장소 2.6만"),
                                 ("831만", "61일 재생 실험 기사 수", "2024-09-15 ~ 11-14")]):
    x = 0.6 + i * 4.15
    box(s, x, 1.75, 3.85, 2.05, PAGE)
    stat(s, x + 0.35, 1.95, 3.3, v, l, color=PURPLE if i < 2 else ORANGE, sub=sub)
for i, (q, t, d) in enumerate([("Q1", "메모리를 줄여도 지금의 화제를 찾을 수 있을까?",
                                "점수가 낮은 키를 지우면(θ) 메모리는 얼마나 줄고, 순위는 얼마나 달라질까"),
                               ("Q2", "해외에서 급부상한 사건, 한국 언론도 보도했을까?",
                                "영어 기사에서 뜬 사건을 한국어 기사에서 다시 검색")]):
    y = 4.25 + i * 1.3
    badge(s, 0.6, y + 0.08, q, fill=PURPLE if i == 0 else ORANGE, d=0.62, size=15)
    text(s, 1.45, y, 11.2, 0.5, t, size=20, bold=True)
    text(s, 1.45, y + 0.5, 11.2, 0.4, d, size=15, color=INK2)

# ---------------------------------------------------------------- 3 method
s = content_slide(3, "02  방법", "교재 4장의 스트림 알고리즘 활용",
    "교재 4장에서 배운 지수 감쇠 윈도우를 썼습니다. "
    "기사에 이름이 나올 때마다 1점을 더하고, 시간이 지날수록 점수를 조금씩 줄입니다. "
    "점수가 기준값인 세타보다 낮아지면 그 이름을 지워 메모리를 아낍니다.\n"
    "단기 점수와 장기 점수를 비교해 최근에 언급이 부쩍 늘어난 이름을 찾습니다. "
    "DGIM으로는 최근 기사 중 몇 건에 그 이름이 나왔는지 추정합니다.")
cards = [("감쇠 윈도우", "4.7절", "s ← s·(1−c) + 1", "키워드 목록 없이 최근 기사에 더 큰 가중치. 반감기 7일(HuffPost), 72·168·720시간(GKG)", PURPLE),
         ("θ 삭제", "4.7절", "s < θ  →  삭제", "꼬리 키를 지워 메모리 절약. 점수 오차 상한은 θ/(1−θ)", ORANGE),
         ("급상승", "감쇠 창 2개", "짧은 창 ÷ 긴 창", "평소 비율보다 갑자기 늘어난 키. 순위보다 먼저 포착", AQUA),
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
s = content_slide(4, "03  발전 과정", "세 단계로 넓혀 온 데이터와 질문",
    "먼저 허프포스트 기사 제목 21만 건으로 실험했습니다. "
    "이어서 여러 매체가 61일간 보도한 기사 831만 건을 시간순으로 처리했습니다. "
    "1.0에서는 이 방법을 실시간 뉴스에 적용했습니다.")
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
s = content_slide(5, "04  결과 ① HuffPost", "θ 삭제: 메모리는 크게 줄고 순위는 거의 그대로",
    "허프포스트 실험에서 0.5점 미만인 키워드를 지우자 저장하는 키워드 수가 약 93% 줄었습니다. "
    "모든 키워드를 남겨 둔 경우와 비교해도 상위 20개는 평균 99.9% 겹쳤습니다.")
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
s = content_slide(6, "05  결과 ② GDELT GKG 2024", "831만 건에서도 θ는 꼬리 키만 삭제",
    "GDELT에서는 반감기를 일주일로 두고 같은 기준을 적용했습니다. "
    "저장 항목 수는 62% 줄었고, 180번 비교하는 동안 상위 20개 항목은 매번 일치했습니다.")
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
s = content_slide(7, "06  실시간 시스템", "15분마다 수집해 만드는 급부상 사건 카드",
    "그럼 국내 보도는 어떻게 찾을까요? "
    "15분마다 새 기사를 수집해 비슷한 시기에 언급이 급증한 인물과 기관, 장소를 하나의 사건으로 묶습니다. "
    "언어 모델이 사건 제목을 보고 한국어 검색어를 만들면, 이 검색어로 구글 뉴스 한국판에서 관련 기사를 찾습니다. "
    "구글 뉴스 자동 검색은 평가 기간에만 사용했고, 지금은 약관 문제로 중단했습니다.")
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
text(s, 0.6, 6.65, 12.1, 0.35, "* Google 뉴스 자동 조회는 평가 기간(2026-10-31 ~ 12-01)에만 사용. robots.txt·약관 문제로 현재 기본값은 꺼짐", size=11, color=MUTED)

# ---------------------------------------------------------------- 8 live screen
s = content_slide(8, "07  실시간 화면", "해외에서 뜬 사건과 한국 보도 여부를 한 화면에",
    "시연에는 12월 1일에 저장한 데이터를 씁니다. "
    "영어 기사 약 288만 건을 수집했고, 빠진 시간대는 없었습니다.\n"
    "처음 말씀드린 사건이 바로 이 카드에 있습니다. "
    "해외 매체 157곳이 다뤘지만, 여기 보이는 한국어 검색어로는 기사를 한 건도 찾지 못했습니다. "
    "그래서 ‘미보도 추정’이라고 표시했습니다.\n"
    "이 카드에는 경고가 붙었습니다. "
    "근거 기사가 모두 한 사이트에서 왔고, 어느 제목에도 이 사람의 이름이 없습니다. "
    "그런데 같은 사건으로 보이는 다른 카드에서는 한국어 기사가 10건이나 검색됐습니다.\n"
    "신규 이슈 탭에는 최근 72시간 동안 급부상한 이름들이 나옵니다. "
    "하나를 누르면 시간대별 추이와 근거 기사가 보입니다.")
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
s = content_slide(9, "08  1.0 개선", "개체 이름보다 사건 제목을 먼저",
    "이름만 봐서는 어떤 사건인지 알기 어렵습니다. "
    "카드 66장 중 43장은 카드에 적힌 이름이 근거 기사 제목에 한 번도 나오지 않았습니다. "
    "그래서 사건 제목을 맨 위에 놓고 관련 카드와 경고를 함께 표시했습니다.")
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
s = content_slide(10, "09  결과 ③ 한국 보도 판정", "자동 판정 재현율: v1 11% → v3 89%",
    "자동 판정은 얼마나 믿을 수 있을까요? "
    "저희가 직접 확인한 29건 중 국내 보도가 있었던 사건은 18건입니다.\n"
    "이름만 비교했을 때는 2건, 장소와 주제를 함께 봤을 때는 12건을 찾았습니다. "
    "구글 뉴스에서 한국어로 사건을 검색하자 16건을 찾았습니다. "
    "재현율이 11%에서 89%로 오른 겁니다.\n"
    "해외 매체 50곳 이상이 다룬 주요 사건 15건 중 13건은 국내 언론도 보도했습니다.")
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
text(s, 9.2, 2.6, 3.3, 1.2, ["주요 해외 사건(매체 50곳 이상)은", "87%가 한국에서도 보도됨"], size=14, color=INK2)
box(s, 8.9, 4.2, 3.85, 2.35, PAGE)
text(s, 9.2, 4.4, 3.3, 0.7, "5 / 14", size=34, color=INK2, bold=True)
text(s, 9.2, 5.15, 3.3, 1.2, ["나머지 사건은 36%만 보도.", "공백은 주로 지역·연예 뉴스"], size=14, color=INK2)
text(s, 0.6, 6.65, 8, 0.35, "정답: 사람이 판정한 29건(L3h) · 단위 % · 사후 분석 · 자료: docs/LIVE_RESULTS.md", size=11, color=MUTED)

# ---------------------------------------------------------------- 11 lessons & limits
s = content_slide(11, "10  교훈과 한계", "측정 방법에 따라 달라진 결론",
    "사전에 등록한 이름 비교 방식으로는 해외 사건 193건 중 약 93%가 미보도로 나왔습니다. "
    "직접 확인해 보니 같은 사건을 다뤄도 기사에 등장하는 이름이 달라서 놓친 경우가 많았습니다.\n"
    "새 방식에도 한계가 있습니다. "
    "데이터를 본 뒤 규칙을 만들었고, 평가한 사건도 29건뿐입니다. "
    "이후 서비스에 적용한 검색어 규칙은 아직 평가하지 않았습니다.")
box(s, 0.6, 1.7, 5.6, 4.9, DARK)
text(s, 1.0, 2.0, 4.8, 0.4, "사전 등록 v1 측정", size=14, color=DARK_MUTED, bold=True)
text(s, 1.0, 2.45, 4.8, 1.0, "93.3%", size=60, color=ORANGE, bold=True)
text(s, 1.0, 3.55, 4.8, 0.5, "\"한국은 해외 사건 대부분을 보도하지 않는다\"", size=15, color=DARK_TEXT)
text(s, 1.0, 4.35, 4.8, 1.9, ["사람 검증 결과: 실제 공백이 아니라", "이름 매칭의 한계 (179건은 한국어 기사에서", "이름 자체를 찾지 못함)",
                             "→ 사전 등록과 사람 검증으로 오판 방지"], size=14, color=DARK_TEXT, spacing=3)
limits = [("작은 표본", "사람 판정 29건, 주요 표본의 '미보도'는 2건뿐", ORANGE),
          ("사후 규칙", "v2·v3는 데이터를 본 뒤 정한 규칙. 서비스용 terms-3은 미채점", ORANGE),
          ("Google 뉴스 자동 조회", "평가 기간 기록. robots.txt·약관 문제로 현재 중단", PURPLE),
          ("개체 추출 잡음", "GKG 본문 개체에 주변 인물·오추출이 섞임 (1.0에서 표시로 완화)", PURPLE),
          ("HuffPost 희소 구간", "2018년 이후 하루 약 5건으로 근거가 얇음", MUTED)]
for i, (t, d, c) in enumerate(limits):
    y = 1.75 + i * 0.97
    badge(s, 6.65, y + 0.05, "!", fill=c, d=0.42, size=14)
    text(s, 7.25, y, 5.5, 0.4, t, size=16, bold=True)
    text(s, 7.25, y + 0.4, 5.5, 0.45, d, size=13, color=INK2)

# ---------------------------------------------------------------- 12 reproducibility
s = content_slide(12, "11  재현성", "README대로 처음부터 실행해도 같은 결과",
    "테스트 516개 중 513개가 통과했고, 수집 원본이 필요한 3개는 건너뛰었습니다. "
    "저장해 둔 검색 결과로 다시 채점해도 점수는 같았습니다.")
box(s, 0.6, 1.75, 7.2, 3.6, DARK)
code = [("$ python -m venv .venv", DARK_MUTED), ("$ python -m pip install -r requirements.txt", DARK_MUTED), ("", DARK_MUTED),
        ("$ python -m unittest discover -s tests -t .", WHITE), ("  Ran 516 tests ... OK (skipped=3)", "8FE3BF"), ("", DARK_MUTED),
        ("$ python scripts/gkg_eval_v3.py rescore", WHITE), ("  OK: identical to eval_v3_2026-12-01.json", "8FE3BF"), ("", DARK_MUTED),
        ("$ python app_gkg.py --frozen", WHITE), ("  → http://127.0.0.1:5002", "8FE3BF")]
text(s, 0.95, 2.0, 6.6, 4.3, [[(t, {"color": c})] for t, c in code], size=14, font=MONO)
checks = [("테스트 513 / 516 통과", "3개는 실시간 원본 데이터가 필요해 건너뜀"),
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
    "트렌드 펄스는 저장하는 키워드 수를 줄이면서도 상위 20개를 거의 그대로 찾아냈습니다.\n"
    "처음 질문으로 돌아가면, 검색 결과가 0건이어도 국내 보도가 없었다고 단정할 수는 없습니다. "
    "그래서 검색어와 근거 기사도 함께 보여 줍니다. "
    "저장소의 링크에서 직접 확인하실 수 있습니다. "
    "감사합니다.")
logo(s, 0.8, 0.8, 0.6)
text(s, 0.8, 1.75, 11, 0.8, "정리", size=40, color=WHITE, bold=True)
for i, (v, t) in enumerate([("92.9%↓", "감쇠 윈도우 + θ 삭제: 메모리를 줄여도 화제 순위는 유지 (Top 20 겹침 99.91%)"),
                            ("89%", "실시간 GKG: 해외 급부상 사건의 한국 보도 자동 판정 재현율 (v1 11% → v3)"),
                            ("사전 등록", "사전 등록과 사람 검증으로 '93% 미보도'라는 측정 오류를 걸러냄")]):
    y = 2.85 + i * 1.05
    text(s, 0.8, y, 2.6, 0.7, v, size=30, color=["9085E9", ORANGE, AQUA][i], bold=True, anchor=MSO_ANCHOR.MIDDLE)
    text(s, 3.5, y, 9.0, 0.7, t, size=17, color=DARK_TEXT, anchor=MSO_ANCHOR.MIDDLE)
text(s, 0.8, 6.2, 8, 0.5, "감사합니다  ·  Team cloudnine", size=22, color=WHITE, bold=True)
text(s, 0.8, 6.75, 8, 0.4, "github.com/legendkimofficial/TrendPulse", size=14, color=DARK_MUTED)

assert len(prs.slides) == TOTAL, len(prs.slides)
prs.save(OUT)
print("saved", OUT)
