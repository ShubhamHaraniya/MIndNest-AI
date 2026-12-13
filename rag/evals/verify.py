"""Check that the RAG ablation questions can be answered from the corpus, using the app's own chunker.

    python rag/evals/verify.py

Run it after editing a document or a question. It needs only the backend package on the path (no
database, no model service). Exits with a non-zero status when something is wrong.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))

from rag.evaluation import check  # noqa: E402


def main() -> int:
    report = check(HERE)
    print(f"{report.documents} documents -> {report.chunks} chunks; {report.questions} questions {report.by_type}")
    for note in report.notes:
        print("  note:", note)
    for problem in report.problems:
        print("  PROBLEM:", problem)
    print("OK" if report.ok else f"{len(report.problems)} problem(s)")
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
