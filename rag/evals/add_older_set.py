"""Add the older 168-question set to this lab's questions, so one run covers both.

    python rag/evals/add_older_set.py --documents <folder with the seven PDFs>
    python rag/evals/add_older_set.py --undo

The older questions (`older_set.jsonl`) are about seven English study documents that are not kept in the
repository (the list and what each one is are in `older_set_documents` below). Put those files in one
folder, named exactly like the list (a `.pdf`, or the same name as a `.txt` / `.md` if you already have the
text), and point `--documents` at it. The script then

  1. stops, changing nothing, if any of the seven is missing;
  2. writes each document as text into `corpus/` (PDFs are read with the app's own PDF reader);
  3. adds the older sample document with the hidden-instruction test (`older_set_docs/`);
  4. appends the older questions to `questions.jsonl` (ids start with `older-`; already-added ones are skipped);
  5. runs the same check as `verify.py` and prints any problem.

`--undo` removes the older questions and the documents this script added, leaving the original set.
Adding the documents also gives the original questions more passages to search through, so their scores
can differ from a run without the older set; compare the two sets by their `older-` ids or by question type.
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))

older_set_documents = {
    "en_mcp_interview_cheatsheet": "Model Context Protocol interview cheat sheet",
    "en_harness_engineering_cheatsheet": "Agent harness engineering cheat sheet",
    "en_prompt_context_harness_engineering": "Prompt, context and harness engineering reference",
    "en_knn_cross_validation_viva": "KNN and cross-validation viva question bank",
    "en_plan_execute_verify_replan_slides": "Plan-Execute-Verify-Replan slides",
    "en_english_tenses_part1": "Spoken English course, tense system",
    "en_qwen3_vl_technical_report": "Qwen3-VL technical report",
}
QUESTIONS = HERE / "questions.jsonl"
OLDER = HERE / "older_set.jsonl"
EXTRA_DOCS = HERE / "older_set_docs"
CORPUS = HERE / "corpus"


def read_document(folder: Path, name: str) -> str | None:
    """The text of one document, or None when it is not in the folder."""
    for suffix in (".txt", ".md"):
        candidate = folder / f"{name}{suffix}"
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8")
    pdf = folder / f"{name}.pdf"
    if not pdf.is_file():
        return None
    from rag.ingest import parse_document

    parsed = parse_document("pdf", pdf.read_bytes())
    if parsed.ocr_pages:
        print(f"  warning: {name} has {len(parsed.ocr_pages)} page(s) with no text layer; their text is missing")
    return "\n\n".join(segment.text for segment in parsed.segments)


def question_ids(path: Path) -> list[str]:
    return [json.loads(line)["id"] for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def add(folder: Path) -> int:
    texts: dict[str, str] = {}
    missing = []
    for name in older_set_documents:
        text = read_document(folder, name)
        if text is None:
            missing.append(name)
        else:
            texts[name] = text
    if missing:
        print("Nothing was changed. These documents are not in the folder (as .pdf, .txt or .md):")
        for name in missing:
            print(f"  {name}  ({older_set_documents[name]})")
        return 1

    CORPUS.mkdir(exist_ok=True)
    for name, text in texts.items():
        (CORPUS / f"{name}.txt").write_text(text, encoding="utf-8")
    for extra in sorted(EXTRA_DOCS.glob("*.txt")):
        (CORPUS / extra.name).write_text(extra.read_text(encoding="utf-8"), encoding="utf-8")

    have = set(question_ids(QUESTIONS))
    new_lines = [line for line in OLDER.read_text(encoding="utf-8").splitlines()
                 if line.strip() and json.loads(line)["id"] not in have]
    existing = QUESTIONS.read_text(encoding="utf-8")
    with QUESTIONS.open("a", encoding="utf-8", newline="\n") as handle:
        if existing and not existing.endswith("\n"):
            handle.write("\n")
        handle.write("".join(line + "\n" for line in new_lines))
    print(f"Added {len(texts)} documents, {len(list(EXTRA_DOCS.glob('*.txt')))} sample document and {len(new_lines)} questions.")
    return verify()


def undo() -> int:
    kept = [line for line in QUESTIONS.read_text(encoding="utf-8").splitlines()
            if line.strip() and not json.loads(line)["id"].startswith("older-")]
    QUESTIONS.write_text("".join(line + "\n" for line in kept), encoding="utf-8", newline="\n")
    for name in (*older_set_documents, *(p.stem for p in EXTRA_DOCS.glob("*.txt"))):
        (CORPUS / f"{name}.txt").unlink(missing_ok=True)
    print(f"Back to the original set: {len(kept)} questions.")
    return verify()


def verify() -> int:
    from rag.evaluation import check

    report = check(HERE)
    print(f"{report.documents} documents -> {report.chunks} chunks; {report.questions} questions {report.by_type}")
    for problem in report.problems:
        print("  PROBLEM:", problem)
    print("OK" if report.ok else f"{len(report.problems)} problem(s): fix the phrase or the document, then run verify.py")
    return 0 if report.ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--documents", type=Path, help="folder holding the seven older-set documents")
    parser.add_argument("--undo", action="store_true", help="remove the older questions and documents again")
    args = parser.parse_args()
    if args.undo:
        return undo()
    if not args.documents:
        parser.error("give --documents <folder>, or --undo")
    return add(args.documents)


if __name__ == "__main__":
    raise SystemExit(main())
