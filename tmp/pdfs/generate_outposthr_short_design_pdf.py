from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)


OUT = "/home/arhambasit/Desktop/Project/output/pdf/outposthr-bamboohr-extension-technical-design.pdf"
BLACK = colors.black
WHITE = colors.white


def register_fonts():
    fonts = [
        ("Arial", "/usr/share/fonts/truetype/msttcorefonts/Arial.ttf"),
        ("Arial-Bold", "/usr/share/fonts/truetype/msttcorefonts/Arial_Bold.ttf"),
        ("Arial", "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"),
        ("Arial-Bold", "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"),
    ]
    registered = set()
    for name, path in fonts:
        if name in registered:
            continue
        try:
            pdfmetrics.registerFont(TTFont(name, path))
            registered.add(name)
        except Exception:
            pass
    return "Arial" if "Arial" in registered else "Helvetica", "Arial-Bold" if "Arial-Bold" in registered else "Helvetica-Bold"


FONT, FONT_BOLD = register_fonts()


styles = {
    "title": ParagraphStyle("title", fontName=FONT_BOLD, fontSize=20, leading=24, textColor=BLACK, alignment=TA_LEFT, spaceAfter=8),
    "sub": ParagraphStyle("sub", fontName=FONT, fontSize=9.5, leading=13, textColor=BLACK, spaceAfter=14),
    "h1": ParagraphStyle("h1", fontName=FONT_BOLD, fontSize=12, leading=15, textColor=BLACK, spaceBefore=8, spaceAfter=5),
    "body": ParagraphStyle("body", fontName=FONT, fontSize=8.5, leading=11.5, textColor=BLACK, spaceAfter=4),
    "small": ParagraphStyle("small", fontName=FONT, fontSize=7.6, leading=9.6, textColor=BLACK),
    "cell": ParagraphStyle("cell", fontName=FONT, fontSize=7.4, leading=9.2, textColor=BLACK),
    "cell_bold": ParagraphStyle("cell_bold", fontName=FONT_BOLD, fontSize=7.4, leading=9.2, textColor=BLACK),
}


def p(text, style="body"):
    return Paragraph(text, styles[style])


def bullet(text):
    return p(f"- {text}")


def cell(text, bold=False):
    return Paragraph(text, styles["cell_bold" if bold else "cell"])


def footer(canvas, doc):
    canvas.saveState()
    canvas.setStrokeColor(BLACK)
    canvas.line(doc.leftMargin, 0.48 * inch, doc.pagesize[0] - doc.rightMargin, 0.48 * inch)
    canvas.setFillColor(BLACK)
    canvas.setFont(FONT, 7)
    canvas.drawString(doc.leftMargin, 0.3 * inch, "OutpostHR BambooHR Extension Technical Design")
    canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 0.3 * inch, f"Page {doc.page}")
    canvas.restoreState()


def table(rows, widths):
    t = Table(rows, colWidths=widths, hAlign="LEFT", repeatRows=1)
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), WHITE),
                ("TEXTCOLOR", (0, 0), (-1, -1), BLACK),
                ("GRID", (0, 0), (-1, -1), 0.7, BLACK),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
            ]
        )
    )
    return t


def build():
    doc = BaseDocTemplate(
        OUT,
        pagesize=LETTER,
        leftMargin=0.62 * inch,
        rightMargin=0.62 * inch,
        topMargin=0.55 * inch,
        bottomMargin=0.65 * inch,
    )
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="normal", frames=[frame], onPage=footer)])

    story = []
    story.append(p("OutpostHR BambooHR Extension Technical Design", "title"))
    story.append(p("Short specification for an in-page BambooHR Hiring augmentation layer. The browser extension provides the recruiter interface; the backend performs data access, scoring, storage, and confirmed write-back.", "sub"))

    story.append(p("1. Scope", "h1"))
    story.append(
        table(
            [
                [cell("Area", True), cell("In Scope", True), cell("Out of Scope", True)],
                [cell("User interface"), cell("Inject controls into BambooHR Hiring job and candidate pages. Add score button, score chips, score-only filter/sort, row expansion, and menu action."), cell("Standalone daily HR dashboard. Admin/settings app in MVP.")],
                [cell("Scoring"), cell("Score candidates against the selected BambooHR job. Show component scores, evidence, missing requirements, risks, and recommended next action."), cell("Automatic rejection, autonomous advancement, or hidden scoring rules.")],
                [cell("Interview support"), cell("Generate relevant interview questions from job requirements, candidate strengths, and unclear evidence."), cell("Replacing interviewer judgment or producing final hiring decisions.")],
                [cell("BambooHR write-back"), cell("Draft comments and suggest status changes. Execute write-back only after explicit HR confirmation."), cell("Silent status updates or credential storage in the extension.")],
            ],
            [1.15 * inch, 3.0 * inch, 2.1 * inch],
        )
    )

    story.append(p("2. Architecture", "h1"))
    for item in [
        "The extension detects BambooHR route changes and DOM updates, then injects OutpostHR controls into stable page regions.",
        "The extension sends the selected job context to the OutpostHR backend. It does not store BambooHR API keys or AI provider keys.",
        "The backend reads BambooHR jobs, applications, application details, comments, and statuses through official BambooHR APIs.",
        "The scoring engine extracts job requirements, extracts candidate evidence, computes versioned scores, and returns explanations.",
        "Scores and explanations are cached by job, candidate/application, input hash, scoring version, and model version.",
    ]:
        story.append(bullet(item))

    story.append(p("3. Extension Behavior", "h1"))
    story.append(
        table(
            [
                [cell("BambooHR Area", True), cell("OutpostHR Addition", True)],
                [cell("Job detail header"), cell("Score Candidates button with queued, running, complete, failed, and retry states.")],
                [cell("Candidate table"), cell("OutpostHR score chip per row and score-only filtering/sorting.")],
                [cell("Candidate row menu"), cell("View OutpostHR Analysis action.")],
                [cell("Expanded candidate row"), cell("Overall score, score dimensions, matched evidence, missing requirements, risks, recommended next action, and interview questions.")],
            ],
            [1.7 * inch, 4.55 * inch],
        )
    )

    story.append(PageBreak())
    story.append(p("4. Data Flow", "h1"))
    steps = [
        "HR opens a BambooHR job page.",
        "The extension identifies the job and candidate table.",
        "HR clicks Score Candidates.",
        "The backend fetches authoritative job and application data from BambooHR.",
        "The backend scores each candidate and stores a versioned result.",
        "The extension renders score chips and enables score filtering/sorting.",
        "HR opens a candidate analysis row.",
        "HR may draft a BambooHR comment or confirm a status update.",
    ]
    for idx, step in enumerate(steps, 1):
        story.append(p(f"{idx}. {step}"))

    story.append(p("5. Scoring Output", "h1"))
    story.append(
        table(
            [
                [cell("Output", True), cell("Definition", True)],
                [cell("Overall score"), cell("0-100 candidate-to-job fit score. Label as Strong, Review, or Weak Evidence.")],
                [cell("Resume match"), cell("Evidence found in resume/application data mapped to required and preferred job requirements.")],
                [cell("Experience alignment"), cell("Seniority, role responsibility, domain relevance, and depth of experience.")],
                [cell("Assessment and interview signals"), cell("Included only when available. Missing data is explicitly marked, not inferred.")],
                [cell("Interview questions"), cell("Questions targeted to gaps, risks, and areas where evidence is unclear.")],
            ],
            [1.75 * inch, 4.5 * inch],
        )
    )

    story.append(p("6. Persistence", "h1"))
    for item in [
        "Store BambooHR external IDs, normalized job snapshots, candidate/application references, scoring runs, score results, evidence summaries, and audit events.",
        "Do not persist more candidate data than needed for scoring, display, troubleshooting, and audit requirements.",
        "Encrypt secrets and sensitive candidate artifacts at rest. Restrict access by organization and authenticated user.",
    ]:
        story.append(bullet(item))

    story.append(p("7. Error Handling", "h1"))
    for item in [
        "If BambooHR data cannot be fetched, show a retryable failure state in the extension.",
        "If a candidate lacks usable evidence, return Weak Evidence or Insufficient Data rather than inventing qualifications.",
        "If write-back fails, preserve the draft and display a non-destructive retry state.",
    ]:
        story.append(bullet(item))

    story.append(PageBreak())
    story.append(p("8. Security and Compliance", "h1"))
    for item in [
        "No BambooHR API credentials or AI provider credentials are stored in the extension.",
        "All BambooHR write-back actions require explicit HR confirmation.",
        "No automatic rejection or autonomous hiring decision is allowed in MVP.",
        "Every generated score must include evidence references and a scoring version.",
        "Every comment/status write-back must be audit logged with actor, timestamp, target application, payload summary, and BambooHR result.",
    ]:
        story.append(bullet(item))

    story.append(p("9. MVP Acceptance Criteria", "h1"))
    story.append(
        table(
            [
                [cell("Capability", True), cell("Acceptance Criteria", True)],
                [cell("Page detection"), cell("Extension reliably detects BambooHR job pages and candidate rows after navigation and table updates.")],
                [cell("Scoring"), cell("Score Candidates processes all visible and API-returned candidates for the selected job.")],
                [cell("Display"), cell("Each scored row shows a score chip. Score filtering/sorting works without corrupting BambooHR row actions.")],
                [cell("Analysis"), cell("View OutpostHR Analysis expands the candidate row with scores, evidence, risks, recommendation, and interview questions.")],
                [cell("Write-back"), cell("Comment draft and status suggestion require confirmation and produce audit events.")],
            ],
            [1.55 * inch, 4.7 * inch],
        )
    )

    story.append(p("10. References", "h1"))
    refs = [
        "BambooHR Applicant Tracking API: https://documentation.bamboohr.com/reference/applicant-tracking",
        "Create Application Comment: https://documentation.bamboohr.com/reference/create-application-comment",
        "Update Applicant Status: https://documentation.bamboohr.com/reference/update-applicant-status",
        "Get Job Applications: https://documentation.bamboohr.com/reference/get-applications",
    ]
    for ref in refs:
        story.append(p(ref, "small"))

    doc.build(story)
    print(OUT)


if __name__ == "__main__":
    build()
