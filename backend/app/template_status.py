"""Writes templates/status.json: every WhatsApp text and where its approval stands.

python -m app.template_status            # from the backend folder, after changing a text

Each seller's own approvals are in the wa_templates table. This file is the overview for people;
"approval" is kept as it is in the file, and only changes by hand.
"""

import json
from pathlib import Path

from app.services.templates import LANGUAGE, PDF_TEMPLATES, TEMPLATES, meta_name

FILE = Path(__file__).parent.parent / "templates" / "status.json"


def current(approvals: dict[str, str]) -> list[dict]:
    return [
        {
            "name": name,
            "name_at_meta": meta_name(name),
            "category": "UTILITY",
            "language": LANGUAGE,
            "document_header": name in PDF_TEMPLATES,
            "body": body,
            "approval": approvals.get(name, "not submitted"),
        }
        for name, body in TEMPLATES.items()
    ]


def main() -> None:
    old = json.loads(FILE.read_text("utf-8")) if FILE.exists() else []
    texts = current({t["name"]: t["approval"] for t in old})
    FILE.write_text(json.dumps(texts, ensure_ascii=False, indent=2) + "\n", "utf-8", newline="\n")


if __name__ == "__main__":
    main()
