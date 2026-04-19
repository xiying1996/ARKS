"""Streamlit page for document management - API client version."""

import streamlit as st
from typing import Any
import requests
from datetime import datetime

API_BASE = "http://localhost:8000/api"


def render_page():
    """Render the documents management page."""
    st.title("Document Management")
    st.markdown("Upload and manage your knowledge base documents")

    # Helper functions for API calls
    def api_get(endpoint: str, params: dict[Any, Any] | None = None):
        """Make GET request to API."""
        try:
            response = requests.get(f"{API_BASE}{endpoint}", params=params or {}, timeout=10)
            if response.status_code == 200:
                return response.json()
            return None
        except requests.exceptions.RequestException:
            return None

    def api_post(
        endpoint: str, files: dict[Any, Any] | None = None, data: dict[Any, Any] | None = None
    ):
        """Make POST request to API with files."""
        try:
            response = requests.post(
                f"{API_BASE}{endpoint}", files=files, data=data or {}, timeout=120
            )
            return response
        except requests.exceptions.RequestException:
            return None

    def api_delete(endpoint: str):
        """Make DELETE request to API."""
        try:
            response = requests.delete(f"{API_BASE}{endpoint}", timeout=10)
            return response.status_code == 200
        except requests.exceptions.RequestException:
            return False

    # Upload section
    with st.expander("Upload Document", expanded=True):
        uploaded_file = st.file_uploader(
            "Choose a file",
            type=["pdf", "epub", "txt", "md"],
            help="Supported formats: PDF, EPUB, TXT, Markdown",
        )

        col1, col2 = st.columns(2)
        with col1:
            title = st.text_input("Title (optional)", placeholder="Auto-detected if not provided")
        with col2:
            author = st.text_input("Author (optional)")

        if uploaded_file:
            # Validate file size
            file_size_mb = len(uploaded_file.getbuffer()) / (1024 * 1024)
            max_size_mb = 50

            if file_size_mb > max_size_mb:
                st.error(f"File too large: {file_size_mb:.1f}MB. Max: {max_size_mb}MB")
            else:
                if st.button("Import Document", type="primary"):
                    with st.spinner("Importing document..."):
                        try:
                            files = {"file": (uploaded_file.name, uploaded_file.getvalue())}
                            data = {}
                            if title:
                                data["title"] = title
                            if author:
                                data["author"] = author

                            response = api_post("/documents/upload", files=files, data=data)

                            if response and response.status_code == 200:
                                result = response.json()
                                st.success(
                                    f"Document imported successfully! "
                                    f"({result.get('nodes_created', 0)} nodes created)"
                                )
                                st.rerun()
                            else:
                                st.error(
                                    f"Upload failed: {response.status_code if response else 'Connection error'}"
                                )

                        except Exception as e:
                            st.error(f"Import failed: {str(e)}")

    st.divider()

    # Document list
    st.subheader("Documents")

    # Filters
    col1, col2 = st.columns(2)
    with col1:
        status_filter = st.selectbox(
            "Status",
            options=[None, "pending", "processing", "indexed", "failed"],
            format_func=lambda x: "All" if x is None else x.capitalize(),
        )
    with col2:
        format_filter = st.selectbox(
            "Format",
            options=[None, "pdf", "epub", "txt", "md"],
            format_func=lambda x: "All" if x is None else x.upper(),
        )

    # Fetch documents
    params = {}
    if status_filter:
        params["status"] = status_filter
    if format_filter:
        params["format"] = format_filter

    docs_data = api_get("/documents/", params)
    docs = docs_data.get("documents", []) if docs_data else []

    if not docs:
        st.info("No documents found. Upload your first document above!")
        return

    # Display documents
    for doc in docs:
        with st.container():
            col1, col2, col3 = st.columns([4, 1, 1])

            status_emoji = {
                "pending": "⏳",
                "processing": "🔄",
                "indexed": "✅",
                "failed": "❌",
            }.get(doc.get("status", ""), "❓")

            with col1:
                st.markdown(f"**{status_emoji} {doc.get('title', 'Untitled')}**")
                st.caption(
                    f"by {doc.get('author', 'Unknown')} • "
                    f"{doc.get('format', '?').upper()} • "
                    f"{doc.get('node_count', 0)} nodes"
                )

                if doc.get("status") == "failed" and doc.get("error_message"):
                    st.error(f"Error: {doc.get('error_message')}")

            with col2:
                if doc.get("status") == "indexed":
                    if st.button("Delete", key=f"del_{doc['id']}"):
                        if api_delete(f"/documents/{doc['id']}"):
                            st.rerun()

            with col3:
                if st.button("View", key=f"view_{doc['id']}"):
                    st.session_state[f"view_doc_{doc['id']}"] = True

            st.divider()

            # Expanded details
            if st.session_state.get(f"view_doc_{doc['id']}", False):
                with st.expander("Document Details", expanded=True):
                    col1, col2, col3 = st.columns(3)
                    with col1:
                        st.metric("Nodes", doc.get("node_count", 0))
                    with col2:
                        st.metric("Characters", f"{doc.get('total_chars', 0):,}")
                    with col3:
                        size_k = doc.get("total_chars", 0) / 1000
                        st.metric("Size", f"{size_k:.1f}K")

                    st.markdown(f"**File Path:** `{doc.get('file_path', 'N/A')}`")

                    created_at = doc.get("created_at", "")
                    if created_at:
                        try:
                            dt = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
                            st.markdown(f"**Created:** {dt.strftime('%Y-%m-%d %H:%M:%S')}")
                        except ValueError as e:
                            st.warning(f"日期解析失败: {e}")
                            st.markdown(f"**Created:** {created_at}")

                    updated_at = doc.get("updated_at", "")
                    if updated_at:
                        try:
                            dt = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
                            st.markdown(f"**Updated:** {dt.strftime('%Y-%m-%d %H:%M:%S')}")
                        except ValueError as e:
                            st.warning(f"日期解析失败: {e}")
                            st.markdown(f"**Updated:** {updated_at}")


if __name__ == "__main__":
    render_page()
