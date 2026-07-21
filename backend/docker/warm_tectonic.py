"""Compile the real resume template once so Tectonic is ready without network I/O."""

from app.resume_pdf import compile_latex_pdf, render_resume_latex
from app.resume_schemas import ResumeDraft


draft = ResumeDraft.model_validate(
    {
        "headline": "Backend Engineer",
        "summary": "Builds reliable services and clear customer workflows.",
        "contact": {
            "email": "alex@example.com",
            "phone": "+1 555 0100",
            "linkedin": "linkedin.com/in/alex",
            "location": "Remote",
            "website": "alex.example.com",
        },
        "visibility": {},
        "skills": ["Python", "FastAPI", "PostgreSQL"],
        "experiences": [
            {
                "id": "warmup-experience",
                "company": "Example Company",
                "title": "Software Engineer",
                "dates": "2024 - Present",
                "location": "Remote",
                "description": "Developed reliable APIs for customer workflows.",
                "highlights": ["Improved request latency and service observability."],
            }
        ],
        "projects": [
            {
                "id": "warmup-project",
                "name": "Outpost",
                "role": "Creator",
                "dates": "2026",
                "description": "A conversational resume-tailoring workspace.",
                "url": "https://example.com",
            }
        ],
        "education": [
            {
                "id": "warmup-education",
                "institution": "Example University",
                "degree": "BS Computer Science",
                "dates": "2021 - 2025",
                "location": "Islamabad",
                "description": "Coursework in software systems.",
            }
        ],
    }
)

pdf = compile_latex_pdf(
    render_resume_latex("Alex Rivera", draft),
    compiler="tectonic",
    timeout=180,
)
if not pdf.startswith(b"%PDF-"):
    raise RuntimeError("Tectonic warmup did not produce a PDF")
