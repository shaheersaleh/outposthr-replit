function structuredValue(fact) {
  return fact?.value && typeof fact.value === "object" && !Array.isArray(fact.value)
    ? fact.value
    : {};
}

function personalValue(facts, labels) {
  const wanted = labels.map((label) => label.toLowerCase());
  const fact = facts.find(
    (item) =>
      item.factType === "personal" &&
      wanted.includes(String(item.label || "").trim().toLowerCase()),
  );
  return typeof fact?.value === "string" ? fact.value : "";
}

function dateRange(value) {
  const start = value.startDate || "";
  const end = value.current ? "Present" : value.endDate || "";
  return [start, end].filter(Boolean).join(" - ");
}

export function createResumeDraft(user, job, facts = []) {
  const skills = facts
    .filter((fact) => fact.factType === "skill")
    .map((fact) => (typeof fact.value === "string" ? fact.value : fact.label))
    .filter(Boolean);
  const experiences = facts
    .filter((fact) => fact.factType === "work_experience")
    .map((fact) => {
      const value = structuredValue(fact);
      return {
        id: fact.id,
        company: value.company || fact.label,
        title: value.title || "",
        dates: dateRange(value),
        location: value.location || "",
        description: value.description || value.body || "",
        highlights: Array.isArray(value.highlights) ? value.highlights.filter(Boolean) : [],
      };
    });
  const projects = facts
    .filter((fact) => fact.factType === "project")
    .map((fact) => {
      const value = structuredValue(fact);
      return {
        id: fact.id,
        name: value.name || value.title || fact.label,
        role: value.role || "",
        dates: dateRange(value),
        description: value.description || value.body || "",
        url: value.url || "",
      };
    });
  const education = facts
    .filter((fact) => fact.factType === "education")
    .map((fact) => {
      const value = structuredValue(fact);
      return {
        id: fact.id,
        institution: value.institution || value.title || fact.label,
        degree: value.degree || value.fieldOfStudy || "",
        dates: dateRange(value),
        location: value.location || "",
        description: value.description || value.body || "",
      };
    });

  const headline = job?.title || experiences[0]?.title || "Professional";
  const strengths = skills.length ? skills.slice(0, 4) : (job?.matches || []).slice(0, 4);
  const experienceTitles = experiences.map((item) => item.title).filter(Boolean).slice(0, 2);
  const context = experienceTitles.length
    ? `with experience spanning ${experienceTitles.join(" and ")}`
    : "with a record built from verified career experience";
  const strengthCopy = strengths.length
    ? `Brings relevant strengths in ${strengths.join(", ")} and a practical, outcomes-focused approach.`
    : "Brings an adaptable, outcomes-focused approach and a commitment to clear execution.";

  return {
    headline,
    summary: `${headline} ${context}, now focused on ${job?.title || "the next high-impact opportunity"}${job?.company ? ` at ${job.company}` : ""}. ${strengthCopy}`,
    contact: {
      email: user.email,
      phone: personalValue(facts, ["phone", "phone number"]),
      linkedin: personalValue(facts, ["linkedin"]),
      location: personalValue(facts, ["location"]),
      website: personalValue(facts, ["portfolio", "website"]),
      showPhone: true,
      showLinkedin: true,
    },
    skills,
    experiences,
    projects,
    education,
    additionalSections: [],
    visibility: {
      summary: true,
      experience: true,
      projects: true,
      education: true,
      skills: true,
      additionalSections: true,
    },
  };
}

export function resumeToText(user, draft) {
  const lines = [user.full_name, draft.headline];
  const contact = [
    draft.contact.email,
    draft.contact.location,
    draft.contact.showPhone ? draft.contact.phone : "",
    draft.contact.showLinkedin ? draft.contact.linkedin : "",
    draft.contact.website,
  ].filter(Boolean);
  if (contact.length) lines.push(contact.join(" | "));

  if (draft.visibility.summary && draft.summary) lines.push("", "PROFILE", draft.summary);
  if (draft.visibility.experience && draft.experiences.length) {
    lines.push("", "EXPERIENCE");
    for (const item of draft.experiences) {
      lines.push([item.title, item.company, item.dates].filter(Boolean).join(" | "));
      if (item.description) lines.push(item.description);
      lines.push(...item.highlights.map((highlight) => `- ${highlight}`));
    }
  }
  if (draft.visibility.projects && draft.projects.length) {
    lines.push("", "PROJECTS");
    for (const item of draft.projects) lines.push(item.name, item.description);
  }
  if (draft.visibility.education && draft.education.length) {
    lines.push("", "EDUCATION");
    for (const item of draft.education) lines.push([item.institution, item.degree, item.dates].filter(Boolean).join(" | "));
  }
  if (draft.visibility.additionalSections && draft.additionalSections?.length) {
    for (const section of draft.additionalSections) {
      lines.push("", section.title.toUpperCase(), ...section.items.map((item) => `- ${item}`));
    }
  }
  if (draft.visibility.skills && draft.skills.length) lines.push("", "SKILLS", draft.skills.join(" | "));
  return lines.filter((line) => line !== undefined).join("\n");
}

function latexEscape(value = "") {
  const replacements = {
    "\\": "\\textbackslash{}",
    "&": "\\&",
    "%": "\\%",
    "$": "\\$",
    "#": "\\#",
    "_": "\\_",
    "{": "\\{",
    "}": "\\}",
    "~": "\\textasciitilde{}",
    "^": "\\textasciicircum{}",
  };
  return String(value || "")
    .replace(/[\u2011\u2013\u2014]/g, "-")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/[\\&%$#_{}~^]/g, (character) => replacements[character]);
}

export function resumeToLatex(user, draft) {
  const contact = [
    draft.contact.email,
    draft.contact.location,
    draft.contact.showPhone ? draft.contact.phone : "",
    draft.contact.showLinkedin ? draft.contact.linkedin : "",
    draft.contact.website,
  ];
  const join = (values, separator) => values.filter(Boolean).map(latexEscape).join(separator);
  const inlineSkills = (values) => {
    const content = join(values, "\\,\\textbullet\\,\\allowbreak{}");
    return content ? `{\\raggedright\\emergencystretch=2em\\relax\n${content}\n\\par}` : "";
  };
  const lines = [
    "\\documentclass[10pt,a4paper]{article}",
    "\\usepackage[a4paper,margin=0.5in]{geometry}",
    "\\usepackage[T1]{fontenc}",
    "\\usepackage{lmodern}",
    "\\usepackage{xcolor}",
    "\\usepackage{enumitem}",
    "\\usepackage{titlesec}",
    "\\usepackage[hidelinks]{hyperref}",
    "\\usepackage{microtype}",
    "\\pagestyle{empty}",
    "\\setlength{\\parindent}{0pt}",
    "\\setlength{\\parskip}{0pt}",
    "\\raggedbottom",
    "\\definecolor{resumeheading}{HTML}{202936}",
    "\\definecolor{resumeaccent}{HTML}{9CA3AF}",
    "\\definecolor{resumemuted}{HTML}{5F6878}",
    "\\titleformat{\\section}{\\large\\bfseries\\color{resumeheading}}{}{0pt}{}[\\color{resumeaccent}\\titlerule]",
    "\\titlespacing*{\\section}{0pt}{6pt}{3pt}",
    "\\setlist[itemize]{leftmargin=14pt,itemsep=1pt,topsep=1pt,parsep=0pt,partopsep=0pt}",
    "\\begin{document}",
    "\\fontsize{9.2}{10.8}\\selectfont",
    "\\begin{center}",
    `{\\LARGE\\bfseries\\color{resumeheading} ${latexEscape(user.full_name)}}\\par`,
    "\\vspace{2pt}",
    `{\\normalsize\\color{resumemuted} ${latexEscape(draft.headline)}}\\par`,
  ];
  const contactLine = join(contact, " \\enspace\\textbar\\enspace ");
  if (contactLine) {
    lines.push("\\vspace{3pt}", `{\\small ${contactLine}}\\par`);
  }
  lines.push(
    "\\end{center}",
    "\\vspace{-3pt}",
  );
  if (draft.visibility.summary && draft.summary) {
    lines.push("\\section*{Profile}", latexEscape(draft.summary), "\\par");
  }
  if (draft.visibility.experience && draft.experiences.length) {
    lines.push("\\section*{Experience}");
    for (const item of draft.experiences) {
      lines.push(`\\textbf{${latexEscape(item.title || item.company)}} \\hfill {\\small ${latexEscape(item.dates)}}\\par`);
      const organization = join([item.company, item.location], " \\enspace\\textbullet\\enspace ");
      if (organization) lines.push(`{\\itshape\\color{resumemuted} ${organization}}\\par`);
      if (item.description) lines.push(latexEscape(item.description), "\\par");
      if (item.highlights.length) {
        lines.push("\\begin{itemize}", ...item.highlights.map((highlight) => `\\item ${latexEscape(highlight)}`), "\\end{itemize}");
      }
      lines.push("\\vspace{1pt}");
    }
  }
  if (draft.visibility.projects && draft.projects.length) {
    lines.push("\\section*{Projects}");
    for (const item of draft.projects) {
      lines.push(`\\textbf{${latexEscape(item.name)}} \\hfill {\\small ${latexEscape(item.dates)}}\\par`);
      if (item.role) lines.push(`{\\itshape\\color{resumemuted} ${latexEscape(item.role)}}\\par`);
      if (item.description) lines.push(latexEscape(item.description), "\\par");
      lines.push("\\vspace{1pt}");
    }
  }
  if (draft.visibility.education && draft.education.length) {
    lines.push("\\section*{Education}");
    for (const item of draft.education) {
      lines.push(`\\textbf{${latexEscape(item.institution)}} \\hfill {\\small ${latexEscape(item.dates)}}\\par`);
      const detail = join([item.degree, item.location], " \\enspace\\textbullet\\enspace ");
      if (detail) lines.push(`{\\color{resumemuted} ${detail}}\\par`);
      if (item.description) lines.push(latexEscape(item.description), "\\par");
      lines.push("\\vspace{1pt}");
    }
  }
  if (draft.visibility.additionalSections && draft.additionalSections?.length) {
    for (const section of draft.additionalSections) {
      lines.push(`\\section*{${latexEscape(section.title)}}`);
      if (section.items.length) {
        lines.push("\\begin{itemize}", ...section.items.map((item) => `\\item ${latexEscape(item)}`), "\\end{itemize}");
      }
    }
  }
  if (draft.visibility.skills && draft.skills.length) {
    const skills = inlineSkills(draft.skills);
    if (skills) lines.push("\\section*{Skills}", skills);
  }
  lines.push("\\end{document}");
  return lines.join("\n");
}
