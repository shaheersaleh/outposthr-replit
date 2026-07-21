from PIL import Image, ImageDraw, ImageFont


OUT = "/home/arhambasit/Desktop/Project/output/pdf/outposthr-extension-flowchart.png"


W, H = 2400, 1400
BG = "#F8FAFC"
INK = "#172033"
MUTED = "#64748B"
BORDER = "#CBD5E1"
GREEN = "#1D7A21"
TERRACOTTA = "#BF2A0D"
BLUE = "#2563EB"
AMBER_BG = "#FFF7ED"
RED_BG = "#FEF2F2"
WHITE = "#FFFFFF"


def font(size, bold=False):
    paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]
    for path in paths:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default()


TITLE = font(58, True)
SUBTITLE = font(28)
BOX_TITLE = font(27, True)
BOX_TEXT = font(22)
SMALL = font(22)


def rounded(draw, xy, fill=WHITE, outline=BORDER, width=3, radius=28):
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)


def centered(draw, text, box, fnt, fill=INK, y_offset=0):
    x1, y1, x2, y2 = box
    bbox = draw.textbbox((0, 0), text, font=fnt)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text((x1 + (x2 - x1 - tw) / 2, y1 + (y2 - y1 - th) / 2 + y_offset), text, font=fnt, fill=fill)


def draw_box(draw, x, y, w, h, title, lines, fill=WHITE, outline=BORDER, width=3):
    rounded(draw, (x, y, x + w, y + h), fill=fill, outline=outline, width=width)
    centered(draw, title, (x, y + 18, x + w, y + 58), BOX_TITLE)
    line_y = y + 82
    for line in lines:
        centered(draw, line, (x + 12, line_y, x + w - 12, line_y + 32), BOX_TEXT, fill=MUTED)
        line_y += 34


def arrow(draw, start, end, color=MUTED, width=5):
    x1, y1 = start
    x2, y2 = end
    draw.line((x1, y1, x2, y2), fill=color, width=width)
    dx = x2 - x1
    dy = y2 - y1
    if abs(dx) >= abs(dy):
        sign = 1 if dx >= 0 else -1
        points = [(x2, y2), (x2 - 24 * sign, y2 - 14), (x2 - 24 * sign, y2 + 14)]
    else:
        sign = 1 if dy >= 0 else -1
        points = [(x2, y2), (x2 - 14, y2 - 24 * sign), (x2 + 14, y2 - 24 * sign)]
    draw.polygon(points, fill=color)


def elbow_arrow(draw, points, color=MUTED, width=5):
    for idx in range(len(points) - 1):
        draw.line((*points[idx], *points[idx + 1]), fill=color, width=width)
    arrow(draw, points[-2], points[-1], color=color, width=width)


img = Image.new("RGB", (W, H), BG)
draw = ImageDraw.Draw(img)

draw.text((120, 90), "OutpostHR BambooHR Extension Flow", font=TITLE, fill=INK)
draw.text(
    (122, 165),
    "Browser extension augments BambooHR in-place while OutpostHR backend owns data access, scoring, storage, and write-back safety.",
    font=SUBTITLE,
    fill=MUTED,
)

top_y = 330
box_w = 330
box_h = 220
gap = 34
xs = [95 + i * (box_w + gap) for i in range(6)]

main = [
    ("1. BambooHR Page", ["Hiring job page", "Candidate table", "Row action menu"], "#F8FAFC", GREEN),
    ("2. Content Script", ["Detect page state", "Inject OutpostHR UI", "Watch DOM changes"], WHITE, BORDER),
    ("3. OutpostHR API", ["Authenticate extension", "Queue scoring job", "Return score state"], WHITE, BORDER),
    ("4. BambooHR API", ["Read jobs", "Read applications", "Read details"], WHITE, BORDER),
    ("5. Scoring Engine", ["Extract requirements", "Compare evidence", "Generate questions"], WHITE, BORDER),
    ("6. Injected Results", ["Score chips", "Score filters", "Expanded analysis"], "#F8FAFC", GREEN),
]

for i, (title, lines, fill, outline) in enumerate(main):
    draw_box(draw, xs[i], top_y, box_w, box_h, title, lines, fill=fill, outline=outline, width=4 if outline == GREEN else 3)
    if i < len(main) - 1:
        arrow(draw, (xs[i] + box_w + 6, top_y + box_h // 2), (xs[i + 1] - 8, top_y + box_h // 2))

lower_y = 800
draw_box(draw, 170, lower_y, 390, 205, "HR Actions", ["Click Score Candidates", "Filter or sort by score", "Open row analysis"], fill=AMBER_BG, outline=TERRACOTTA, width=4)
elbow_arrow(draw, [(365, lower_y), (365, 660), (xs[1] + 160, 660), (xs[1] + 160, top_y + box_h + 8)], color=TERRACOTTA)

draw_box(draw, 710, lower_y, 430, 205, "Stored Outputs", ["Candidate-job scores", "Evidence summaries", "Audit records"], fill=WHITE, outline=BORDER)
elbow_arrow(draw, [(xs[4] + 150, top_y + box_h + 8), (xs[4] + 150, 675), (925, 675), (925, lower_y - 8)], color=BLUE)

draw_box(draw, 1285, lower_y, 450, 205, "Optional Write-Back", ["Draft BambooHR comment", "Confirmed status update", "No silent decisions"], fill=WHITE, outline=BORDER)
elbow_arrow(draw, [(xs[5] + 150, top_y + box_h + 8), (xs[5] + 150, 690), (1510, 690), (1510, lower_y - 8)], color=BLUE)
arrow(draw, (1390, lower_y - 8), (xs[3] + 165, top_y + box_h + 8), color=MUTED)

draw_box(draw, 1860, lower_y, 390, 205, "Safety Boundary", ["No API keys in extension", "Human confirmation", "No auto-reject"], fill=RED_BG, outline=TERRACOTTA, width=4)

draw.text((120, 1135), "MVP behavior", font=BOX_TITLE, fill=GREEN)
mvp_lines = [
    "HR stays on BambooHR. OutpostHR adds a scoring button, score column/chips, score filtering, row expansion, evidence, risks,",
    "recommended next action, relevant interview questions, BambooHR comment drafts, and confirmed status suggestions.",
]
for i, line in enumerate(mvp_lines):
    draw.text((120, 1190 + i * 36), line, font=SMALL, fill=INK)

draw.text((120, 1290), "Excluded: top candidates summary panel, admin/settings app, missing-data filters, automatic rejection, and autonomous hiring decisions.", font=SMALL, fill=MUTED)

img.save(OUT, quality=95)
print(OUT)
