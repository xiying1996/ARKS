#!/usr/bin/env python3
"""Rebuild index from imported documents"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from app.storage.database import init_db
from app.storage.document_store import DocumentStore
from app.services.index_manager import get_index_manager
from app.parsers.base import ParserFactory


def main():
    db = init_db()
    store = DocumentStore(db)
    index_mgr = get_index_manager()

    # Get all indexed documents
    docs = store.list(limit=100)
    print(f"Found {len(docs)} documents in database")

    for doc in docs:
        print(f"\nIndexing: {doc.title}")

        # Check if already indexed
        existing = index_mgr.get_document_nodes(doc.title)
        if existing:
            print(f"  Already indexed ({len(existing)} nodes), skipping")
            continue

        # Parse the document
        try:
            parser = ParserFactory.get_parser(doc.file_path)
            nodes = parser.parse(doc.file_path)
            print(f"  Parsed {len(nodes)} nodes")

            # Add to index
            index_mgr.add_nodes(nodes)
            print(f"  Added to index")

        except Exception as e:
            print(f"  Error: {e}")

    # Report index stats
    all_nodes = index_mgr.get_all_nodes()
    print(f"\nIndex complete: {len(all_nodes)} total nodes")

    # Test search
    print("\nTest search for '行为经济学':")
    results = index_mgr.search("行为经济学", top_k=3)
    for r in results:
        print(f"  - {r.title[:50]} (type: {r.node_type})")


if __name__ == "__main__":
    main()
