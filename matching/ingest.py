import re
import pdfplumber
from docx import Document
from matching.models import RawCV

def ingest(path: str) -> RawCV:
    ext = path.rsplit(".", 1)[-1].lower()

    if ext == "txt":
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()

    elif ext == "pdf":
        with pdfplumber.open(path) as pdf:
            pages = [page.extract_text() or "" for page in pdf.pages]
        text = "\n".join(pages)

    elif ext == "docx":
        doc = Document(path)
        text = "\n".join(p.text for p in doc.paragraphs)

    else:
        raise ValueError(f"Unsupported file type: {ext}")

    text = re.sub(r'\n{3,}', '\n\n', text)   # collapse excess blank lines
    text = re.sub(r'[ \t]+', ' ', text)       # normalize inline whitespace
    text = text.strip()

    return RawCV(source_path=path, raw_text=text)
