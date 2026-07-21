from PIL import Image, ImageDraw, ImageFont


OUT = "/home/arhambasit/Desktop/Project/output/pdf/outposthr-bamboohr-activity-diagram.png"
W, H = 2100, 2800
BLACK, WHITE = "#000000", "#FFFFFF"


def load_font(size, bold=False):
    paths = [
        "/usr/share/fonts/truetype/msttcorefonts/Arial_Bold.ttf" if bold else "/usr/share/fonts/truetype/mstcorefonts/Arial.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in paths:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default()


TITLE = load_font(52, True)
NODE = load_font(33)
NOTE = load_font(26)

img = Image.new("RGB", (W, H), WHITE)
d = ImageDraw.Draw(img)


def draw_centered(text, box, font):
    x1, y1, x2, y2 = box
    lines = text.split("\n")
    sizes = [d.textbbox((0, 0), line, font=font) for line in lines]
    heights = [size[3] - size[1] for size in sizes]
    total = sum(heights) + 12 * (len(lines) - 1)
    y = y1 + (y2 - y1 - total) / 2
    for line, size, height in zip(lines, sizes, heights):
        width = size[2] - size[0]
        d.text((x1 + (x2 - x1 - width) / 2, y), line, font=font, fill=BLACK)
        y += height + 12


def activity(y, label, height=120):
    x1, x2 = 450, W - 450
    box = (x1, y, x2, y + height)
    d.rounded_rectangle(box, radius=22, fill=WHITE, outline=BLACK, width=4)
    draw_centered(label, box, NODE)
    return box


def arrow(y1, y2):
    x = W // 2
    d.line((x, y1, x, y2), fill=BLACK, width=4)
    d.polygon([(x, y2), (x - 16, y2 - 26), (x + 16, y2 - 26)], fill=BLACK)


def start(y):
    x = W // 2
    d.ellipse((x - 20, y - 20, x + 20, y + 20), fill=BLACK)
    return y + 20


def end(y):
    x = W // 2
    d.ellipse((x - 34, y - 34, x + 34, y + 34), fill=WHITE, outline=BLACK, width=4)
    d.ellipse((x - 21, y - 21, x + 21, y + 21), fill=BLACK)


d.text((110, 70), "OutpostHR BambooHR Extension Activity Diagram", font=TITLE, fill=BLACK)
d.line((110, 145, W - 110, 145), fill=BLACK, width=3)

tail = start(245)
steps = [
    (340, "HR opens a BambooHR job's Candidates view"),
    (560, "Extension adds the OutpostHR Score Candidates control"),
    (780, "HR starts the scoring run"),
    (1000, "OutpostHR retrieves job, application, resume,\nand available assessment or interview data"),
    (1250, "Score candidates and prepare explanations\nfrom resume evidence, gaps, risks, and evaluation inputs"),
    (1510, "Show candidate score chips, ranking, and score filter\ndirectly in BambooHR"),
    (1770, "HR opens OutpostHR Analysis from the candidate action menu"),
    (2010, "Expand candidate analysis with score dimensions, matched evidence,\nmissing requirements, risks, and relevant interview questions"),
    (2280, "HR reviews results and confirms any comment\nor status update to write back to BambooHR"),
]

for index, (y, label) in enumerate(steps):
    height = 150 if "\n" in label else 120
    box = activity(y, label, height)
    arrow(tail + 30, box[1] - 28)
    tail = box[3]

arrow(tail + 30, 2545)
end(2585)

d.text((110, 2695), "Scores are advisory. BambooHR write-back occurs only after an HR user confirms the action.", font=NOTE, fill=BLACK)
img.save(OUT, quality=95)
print(OUT)
