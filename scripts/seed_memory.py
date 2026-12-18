"""Write the operating notes into long-term memory."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.session import init_db
from app.knowledge.corpus import DOCUMENTS
from app.memory.store import get_memory_store


def main() -> None:
    init_db()
    store = get_memory_store()
    for doc in DOCUMENTS:
        store.remember(f"{doc['title']}: {doc['body']}", kind="operating_note")
        print(doc["id"])


if __name__ == "__main__":
    main()
