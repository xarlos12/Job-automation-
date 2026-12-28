"""Shared vocabulary for ranking, search and transparent skill comparisons."""

import re

SKILLS = [
    "Java",
    "JavaScript",
    "TypeScript",
    "Python",
    "C",
    "C++",
    "C#",
    "Go",
    "Kotlin",
    "Rust",
    "SQL",
    "NoSQL",
    "PostgreSQL",
    "MySQL",
    "MongoDB",
    "Redis",
    "React",
    "Angular",
    "Vue",
    "Node.js",
    "Docker",
    "Kubernetes",
    "AWS",
    "Azure",
    "Git",
    "Linux",
    "Excel",
    "Tableau",
    "Figma",
    "Swift",
    "Django",
    "Flask",
    "FastAPI",
    "Terraform",
    "Spark",
    "Pandas",
    "TensorFlow",
    "PyTorch",
    "HTML",
    "CSS",
    "PHP",
    "Ruby",
    "Scala",
    "Android",
] + ["Spring Boot", "Power BI", "Machine learning"]


def normalize(text):
    text = re.sub(r"\b(node|react|vue)[.\s-]*js\b", r"\1", text.lower())
    text = re.sub(r"\bgolang\b", "go", text)
    return " ".join(re.findall(r"[\w]+(?:\+\+|#)?", text))


def facets(title, description, location):
    text = title + " " + description
    values = {}
    for key, source, options in [
        (
            "Type",
            title + " " + description[:400],
            {
                "Internship": r"intern(?:ship)?s?",
                "Apprenticeship": r"apprentice(?:ship)?s?",
                "Full-time": r"full[ -]?time",
            },
        ),
        (
            "Mode",
            location + " " + title + " " + description[:400],
            {"Hybrid": "hybrid", "On-site": r"on[ -]?site", "Remote": "remote"},
        ),
    ]:
        for label, pattern in options.items():
            if re.search(r"\b" + pattern + r"\b", source, re.IGNORECASE):
                values[key] = label
                break
    if re.search(
        r"\b(?:freshers?|entry[- ]level|new grad(?:uate)?s?|no (?:prior )?experience (?:required|needed)|0(?:\+|\s*[-–]\s*\d+)? years?)\b",
        text,
        re.IGNORECASE,
    ):
        values["Level"] = "Entry level"
    pay = re.search(
        r"(?i)\bpaid internship\b|(?:₹|\bINR\s*|\$)\s*\d[\d,.]*\s*(?:k|lakh|lpa|per (?:month|year|hour)|/(?:month|year|hour|mo|hr))\b|\b\d+(?:\.\d+)?\s*LPA\b",
        description,
    )
    if pay:
        values["Pay"] = "Pay mentioned"
    return values


def gaps(row, profile):
    text = " " + normalize(row["title"] + " " + (row["description"] or "")) + " "
    known = {normalize(s) for s in profile.get("core_skills", [])}
    resume = " " + normalize(profile.get("resume") or "") + " "
    mentioned = [s for s in SKILLS if " " + normalize(s) + " " in text]
    found = [
        s
        for s in mentioned
        if normalize(s) in known or " " + normalize(s) + " " in resume
    ]
    return found, [s for s in mentioned if s not in found]
