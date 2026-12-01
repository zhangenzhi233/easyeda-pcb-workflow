# /// script
# requires-python = ">=3.10"
# dependencies = ["pypdf>=5,<7"]
# ///
"""Find terms and record short page excerpts in an already obtained manufacturer PDF."""
import argparse
import hashlib
import io
import json
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError


def compact(value):
    return " ".join(value.split())


def inspect_pdf(path, terms, pages):
    data = path.read_bytes()
    if b"%PDF-" not in data[:1024]:
        raise ValueError("Expected a PDF. Check whether the manufacturer returned an HTML page.")
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        raise ValueError("The PDF needs a password.")
    count = len(reader.pages)
    invalid = [page for page in pages if not 1 <= page <= count]
    if invalid:
        raise ValueError(f"PDF page numbers must be between 1 and {count}: {invalid}")
    queries = {term: compact(term).casefold() for term in terms}
    if any(not term for term in queries.values()):
        raise ValueError("Search terms must include visible text.")
    hits = {term: [] for term in queries}
    excerpts = {}
    for number in range(1, count + 1) if queries else sorted(set(pages)):
        content = compact(reader.pages[number - 1].extract_text() or "")
        if number in pages:
            excerpts[number] = {
                "text_excerpt": content[:1200],
                "readable_text": bool(content),
            }
        folded = content.casefold()
        for term, search in queries.items():
            if search in folded:
                hits[term].append(number)
    return {
        "file": path.name,
        "sha256": hashlib.sha256(data).hexdigest(),
        "page_count": count,
        "page_numbering": "PDF order, first page is 1",
        "matches": hits,
        "selected_pages": excerpts,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--find", action="append", default=[], metavar="TEXT")
    parser.add_argument("--pages", nargs="+", type=int, default=[], metavar="N")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if not (args.find or args.pages):
        parser.error("Provide --find or --pages.")
    try:
        report = inspect_pdf(args.pdf, args.find, args.pages)
        result = json.dumps(report, ensure_ascii=False, indent=2)
        if args.out:
            args.out.write_text(result + "\n", encoding="utf-8")
        else:
            print(result)
    except (OSError, ValueError, PdfReadError) as exc:
        parser.exit(2, f"datasheet_pages: {exc}\n")


if __name__ == "__main__":
    main()
