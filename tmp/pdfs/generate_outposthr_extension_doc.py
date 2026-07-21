from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import LETTER, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    Flowable,
    KeepTogether,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)


OUTPUT = "output/pdf/outposthr-bamboohr-extension-technical-document.pdf"
TITLE = "OutpostHR BambooHR Browser Extension"
SUBTITLE = "Technical Scope, Architecture, and Product Flow"


palette = {
    "ink": colors.HexColor("#172033"),
    "muted": colors.HexColor("#64748B"),
    "light": colors.HexColor("#F8FAFC"),
    "surface": colors.white,
    "border": colors.HexColor("#D8DEE8"),
    "green": colors.HexColor("#1D7A21"),
    "terracotta": colors.HexColor("#BF2A0D"),
    "amber": colors.HexColor("#B7791F"),
    "blue": colors.HexColor("#2563EB"),
}


styles = getSampleStyleSheet()
styles.add(
    ParagraphStyle(
        name="DocTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=24,
        leading=29,
        textColor=palette["ink"],
        alignment=TA_LEFT,
        spaceAfter=8,
    )
)
styles.add(
    ParagraphStyle(
        name="Subtitle",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=11,
        leading=16,
        textColor=palette["muted"],
        spaceAfter=20,
    )
)
styles.add(
    ParagraphStyle(
        name="H1",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=19,
        textColor=palette["green"],
        spaceBefore=10,
        spaceAfter=8,
    )
)
styles.add(
    ParagraphStyle(
        name="H2",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11.5,
        leading=15,
        textColor=palette["ink"],
        spaceBefore=8,
        spaceAfter=5,
    )
)
styles.add(
    ParagraphStyle(
        name="Body",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=9.2,
        leading=13.2,
        textColor=palette["ink"],
        spaceAfter=6,
    )
)
styles.add(
    ParagraphStyle(
        name="Small",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=8,
        leading=11,
        textColor=palette["muted"],
    )
)
styles.add(
    ParagraphStyle(
        name="Mono",
        parent=styles["BodyText"],
        fontName="Courier",
        fontSize=8,
        leading=10.5,
        textColor=palette["ink"],
    )
)
styles.add(
    ParagraphStyle(
        name="Cell",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=8,
        leading=10.5,
        textColor=palette["ink"],
    )
)
styles.add(
    ParagraphStyle(
        name="CellHead",
        parent=styles["BodyText"],
        fontName="Helvetica-Bold",
        fontSize=8,
        leading=10,
        textColor=palette["ink"],
    )
)
styles.add(
    ParagraphStyle(
        name="Center",
        parent=styles["BodyText"],
        fontName="Helvetica-Bold",
        fontSize=8,
        leading=10,
        alignment=TA_CENTER,
        textColor=palette["ink"],
    )
)


def p(text, style="Body"):
    return Paragraph(text, styles[style])


def bullet(text):
    return p(f"- {text}", "Body")


def cell(text, head=False):
    return Paragraph(text, styles["CellHead" if head else "Cell"])


def footer(canvas, doc):
    canvas.saveState()
    width, _ = doc.pagesize
    canvas.setStrokeColor(palette["border"])
    canvas.line(doc.leftMargin, 0.48 * inch, width - doc.rightMargin, 0.48 * inch)
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(palette["muted"])
    canvas.drawString(doc.leftMargin, 0.3 * inch, "OutpostHR technical planning document")
    canvas.drawRightString(width - doc.rightMargin, 0.3 * inch, f"Page {doc.page}")
    canvas.restoreState()


def make_doc(path, pagesize=LETTER):
    doc = BaseDocTemplate(
        path,
        pagesize=pagesize,
        leftMargin=0.62 * inch,
        rightMargin=0.62 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.65 * inch,
    )
    frame = Frame(
        doc.leftMargin,
        doc.bottomMargin,
        doc.width,
        doc.height,
        leftPadding=0,
        rightPadding=0,
        topPadding=0,
        bottomPadding=0,
    )
    doc.addPageTemplates([PageTemplate(id="normal", frames=[frame], onPage=footer)])
    return doc


def table(data, widths, header=True):
    tbl = Table(data, colWidths=widths, hAlign="LEFT", repeatRows=1 if header else 0)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1F5F9") if header else colors.white),
                ("TEXTCOLOR", (0, 0), (-1, 0), palette["ink"]),
                ("GRID", (0, 0), (-1, -1), 0.45, palette["border"]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return tbl


def section_card(title, items):
    content = [p(title, "H2")]
    content.extend(bullet(item) for item in items)
    return KeepTogether(content)


def draw_box(canvas, x, y, w, h, title, lines=None, fill="#FFFFFF", stroke="#D8DEE8"):
    canvas.setFillColor(colors.HexColor(fill))
    canvas.setStrokeColor(colors.HexColor(stroke))
    canvas.roundRect(x, y, w, h, 8, stroke=1, fill=1)
    canvas.setFillColor(palette["ink"])
    canvas.setFont("Helvetica-Bold", 9)
    canvas.drawCentredString(x + w / 2, y + h - 17, title)
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(palette["muted"])
    if lines:
        for i, line in enumerate(lines[:4]):
            canvas.drawCentredString(x + w / 2, y + h - 31 - (i * 10), line)


def draw_arrow(canvas, x1, y1, x2, y2):
    canvas.setStrokeColor(palette["muted"])
    canvas.setLineWidth(1.2)
    canvas.line(x1, y1, x2, y2)
    angle = 1 if x2 >= x1 else -1
    canvas.setFillColor(palette["muted"])
    canvas.line(x2, y2, x2 - 7 * angle, y2 + 4)
    canvas.line(x2, y2, x2 - 7 * angle, y2 - 4)


class FlowChart(Flowable):
    def __init__(self):
        super().__init__()
        self.width = 10.0 * inch
        self.height = 4.65 * inch

    def draw(self):
        canvas = self.canv
        canvas.saveState()
        top_y = 3.45 * inch
        box_w = 1.52 * inch
        box_h = 0.84 * inch
        gap = 0.18 * inch
        xs = [0.0 * inch + i * (box_w + gap) for i in range(6)]

        boxes = [
            ("BambooHR Page", ["Hiring job page", "Candidate table"]),
            ("Content Script", ["Detect job + rows", "Inject OutpostHR UI"]),
            ("OutpostHR API", ["Auth session", "Queue scoring job"]),
            ("BambooHR API", ["Jobs", "Applications", "Details"]),
            ("Scoring Engine", ["Resume/job match", "Evidence + questions"]),
            ("Injected Results", ["Score chips", "Filters", "Expanded rows"]),
        ]
        for i, (title, lines) in enumerate(boxes):
            fill = "#F8FAFC" if i in [0, 5] else "#FFFFFF"
            stroke = "#1D7A21" if i in [0, 5] else "#D8DEE8"
            draw_box(canvas, xs[i], top_y, box_w, box_h, title, lines, fill=fill, stroke=stroke)
            if i < len(boxes) - 1:
                draw_arrow(canvas, xs[i] + box_w, top_y + box_h / 2, xs[i + 1], top_y + box_h / 2)

        lower_y = top_y - 1.45 * inch
        draw_box(canvas, 0.2 * inch, lower_y, 2.05 * inch, 0.85 * inch, "User Actions", ["Score Candidates", "Filter by score", "Open analysis"], fill="#FFF7ED", stroke="#BF2A0D")
        draw_arrow(canvas, 1.25 * inch, lower_y + 0.85 * inch, xs[1] + 0.7 * inch, top_y)

        draw_box(canvas, 2.85 * inch, lower_y, 2.25 * inch, 0.85 * inch, "Stored Outputs", ["Scores", "Evidence", "Audit records"], fill="#F8FAFC")
        draw_arrow(canvas, xs[4] + box_w / 2, top_y, 3.98 * inch, lower_y + 0.85 * inch)

        draw_box(canvas, 5.55 * inch, lower_y, 2.25 * inch, 0.85 * inch, "Optional Write-Back", ["Draft comment", "Confirmed status update"], fill="#F8FAFC")
        draw_arrow(canvas, xs[5] + box_w / 2, top_y, 6.68 * inch, lower_y + 0.85 * inch)

        draw_box(canvas, 8.0 * inch, lower_y, 2.0 * inch, 0.85 * inch, "Safety Boundary", ["No API keys in extension", "No auto-reject"], fill="#FEF2F2", stroke="#BF2A0D")

        canvas.setFont("Helvetica-Bold", 10)
        canvas.setFillColor(palette["green"])
        canvas.drawString(0, 0.65 * inch, "Primary UX principle")
        canvas.setFont("Helvetica", 8.2)
        canvas.setFillColor(palette["ink"])
        canvas.drawString(0, 0.43 * inch, "HR remains on BambooHR. OutpostHR adds scoring, filtering, explanations, and interview prompts exactly where the recruiter is already working.")
        canvas.restoreState()


def build_story():
    story = []
    story.append(p(TITLE, "DocTitle"))
    story.append(p(SUBTITLE, "Subtitle"))
    story.append(
        p(
            "This document defines the revised OutpostHR scope: a browser extension that augments BambooHR Hiring pages in-place, backed by an OutpostHR processing service. The goal is to help HR screen candidates faster without asking them to adopt another daily application.",
            "Body",
        )
    )

    story.append(p("1. Product Direction", "H1"))
    story.append(
        table(
            [
                [cell("Decision", True), cell("Scope", True)],
                [cell("Primary interface"), cell("Chrome extension injected into BambooHR Hiring pages.")],
                [cell("Backend role"), cell("Secure API proxy, scoring processor, cache, and audit log.")],
                [cell("Daily HR workflow"), cell("Stay in BambooHR. Use OutpostHR buttons, filters, and expanded row analysis directly on the candidate page.")],
                [cell("Excluded"), cell("Standalone admin/settings app, top candidates summary panel, broad missing-data filters, and automatic hiring decisions.")],
            ],
            [1.65 * inch, 5.6 * inch],
        )
    )

    story.append(p("2. In-Scope Capabilities", "H1"))
    for title, items in [
        (
            "Extension UI Injection",
            [
                "Detect BambooHR Hiring job list and job detail pages.",
                "Detect the selected job, candidate table, candidate rows, and row action menus.",
                "Inject OutpostHR controls using a light visual treatment that sits naturally beside BambooHR controls.",
            ],
        ),
        (
            "Job-Level Candidate Scoring",
            [
                "Add a Score Candidates button on the BambooHR job detail page.",
                "Queue scoring for every candidate in the selected job.",
                "Show progress, pending state, completion, and retry states without leaving BambooHR.",
            ],
        ),
        (
            "Candidate Row Enhancements",
            [
                "Add an OutpostHR score chip per candidate row.",
                "Support score-only filtering and score sorting.",
                "Add View OutpostHR Analysis to the candidate three-dot menu.",
            ],
        ),
        (
            "Expanded Candidate Analysis",
            [
                "Expand a candidate row inline with overall score and component scores.",
                "Show matched resume evidence, missing job requirements, risk flags, and recommended next action.",
                "Suggest relevant interview questions tailored to strengths, gaps, and unclear evidence.",
            ],
        ),
        (
            "BambooHR Write-Back",
            [
                "Generate a recruiter-editable BambooHR comment draft.",
                "Post comments through the backend after HR confirmation.",
                "Suggest status changes, but require explicit confirmation before any BambooHR update.",
            ],
        ),
    ]:
        story.append(section_card(title, items))

    story.append(p("3. Optional Scope", "H1"))
    story.append(
        section_card(
            "Candidate Comparison",
            [
                "Allow HR to select multiple candidates from the BambooHR table.",
                "Show side-by-side score, skills, experience, assessment, interview signals, risks, and recommendation.",
                "Keep this out of MVP unless the basic row scoring workflow is already stable.",
            ],
        )
    )

    story.append(PageBreak())
    story.append(p("4. Architecture", "H1"))
    story.append(
        p(
            "The extension should never hold BambooHR API keys or AI provider keys. It authenticates to OutpostHR, and the backend performs BambooHR API access, scoring, caching, and audit logging.",
            "Body",
        )
    )
    story.append(
        table(
            [
                [cell("Component", True), cell("Responsibility", True), cell("Notes", True)],
                [cell("Chrome extension"), cell("Page detection, DOM injection, UI state, user actions."), cell("Uses stable heuristics and MutationObserver because BambooHR can re-render pages.")],
                [cell("OutpostHR backend"), cell("Auth, BambooHR API client, score queues, AI calls, storage, write-back."), cell("Owns all secrets and durable state.")],
                [cell("BambooHR API"), cell("Jobs, applications, details, comments, statuses."), cell("Official API is source of truth for candidate data.")],
                [cell("Scoring engine"), cell("Requirement extraction, candidate evidence extraction, score generation, interview prompts."), cell("Version all scores and explanations.")],
            ],
            [1.55 * inch, 3.0 * inch, 2.7 * inch],
        )
    )

    story.append(p("5. Scoring Model", "H1"))
    story.append(
        table(
            [
                [cell("Signal", True), cell("Purpose", True), cell("Example Output", True)],
                [cell("Resume match"), cell("Compare resume evidence to job requirements."), cell("Matched HubSpot, campaign analytics; missing people leadership evidence.")],
                [cell("Experience alignment"), cell("Evaluate years, seniority, domain, and responsibility fit."), cell("Strong B2B marketing execution, partial management depth.")],
                [cell("Skills match"), cell("Separate required from preferred requirements."), cell("Required: 8/10 matched. Preferred: 4/7 matched.")],
                [cell("Assessment score"), cell("Include structured assessment data when available."), cell("Assessment unavailable or 84th percentile.")],
                [cell("Interview performance"), cell("Include notes/scores when available."), cell("Strong communication signal, unclear analytics ownership.")],
            ],
            [1.55 * inch, 2.85 * inch, 2.85 * inch],
        )
    )

    story.append(PageBreak())
    story.append(p("6. User Flow", "H1"))
    steps = [
        "HR opens BambooHR Hiring and clicks a job.",
        "The extension detects the job page and injects Score Candidates plus score controls.",
        "HR clicks Score Candidates.",
        "The extension sends the BambooHR page context and selected job identifier to OutpostHR.",
        "OutpostHR fetches authoritative job and application data from BambooHR APIs.",
        "OutpostHR extracts job requirements and candidate evidence, then scores each candidate.",
        "The extension renders score chips and score filters into the BambooHR table.",
        "HR opens View OutpostHR Analysis from the row menu.",
        "The candidate row expands with component scores, evidence, missing requirements, recommendation, and interview questions.",
        "HR optionally drafts a BambooHR comment or confirms a status update.",
    ]
    for i, step in enumerate(steps, start=1):
        story.append(p(f"{i}. {step}", "Body"))

    story.append(p("7. Data And API Requirements", "H1"))
    story.append(
        table(
            [
                [cell("Data", True), cell("Source", True), cell("Stored By OutpostHR", True)],
                [cell("Job description and metadata"), cell("BambooHR jobs/job summaries."), cell("Yes, normalized snapshot and content hash.")],
                [cell("Candidate applications"), cell("BambooHR job applications."), cell("Yes, external IDs and sync metadata.")],
                [cell("Application details/resume data"), cell("BambooHR application details and resume file access when available."), cell("Yes, extracted text and evidence summaries.")],
                [cell("Scores and explanations"), cell("OutpostHR scoring engine."), cell("Yes, versioned and auditable.")],
                [cell("Comments/status updates"), cell("BambooHR write-back after HR confirmation."), cell("Yes, action log and request result.")],
            ],
            [1.65 * inch, 2.75 * inch, 2.85 * inch],
        )
    )

    story.append(p("8. Safety And Compliance Boundaries", "H1"))
    for item in [
        "OutpostHR recommends; it does not make final hiring decisions.",
        "No automatic rejection in MVP.",
        "All comments and status updates require human confirmation.",
        "The extension must not store BambooHR API credentials.",
        "All AI outputs need evidence references and score versioning.",
        "Sensitive candidate data should be minimized, encrypted at rest, and logged only as needed for auditability.",
    ]:
        story.append(bullet(item))

    story.append(p("9. Explicit Exclusions", "H1"))
    for item in [
        "Top Candidates Summary panel is removed from MVP scope.",
        "Admin/Settings web app is removed from MVP scope.",
        "Filters for needs review, missing resume, missing assessment, missing interview notes, and stale candidates are removed.",
        "Candidate comparison is optional, not MVP.",
        "No BambooHR Marketplace app in MVP.",
    ]:
        story.append(bullet(item))

    story.append(p("10. References", "H1"))
    for ref in [
        "BambooHR Applicant Tracking API: https://documentation.bamboohr.com/reference/applicant-tracking",
        "Create Job Application Comment: https://documentation.bamboohr.com/reference/create-application-comment",
        "Update Applicant Status: https://documentation.bamboohr.com/reference/update-applicant-status",
        "Get Job Applications: https://documentation.bamboohr.com/reference/get-applications",
    ]:
        story.append(p(ref, "Small"))

    return story


def build_pdf():
    doc = make_doc(OUTPUT, pagesize=landscape(LETTER))
    story = build_story()
    story.append(PageBreak())
    story.append(p("11. Flow Chart", "H1"))
    story.append(
        p(
            "End-to-end flow for the BambooHR augmentation model, from page injection to scoring and optional write-back.",
            "Body",
        )
    )
    story.append(Spacer(1, 0.1 * inch))
    story.append(FlowChart())
    doc.build(story)


if __name__ == "__main__":
    build_pdf()
