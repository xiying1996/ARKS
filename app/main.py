"""Main entry point for the Streamlit application"""

import sys
from pathlib import Path

# Add project root to path - must be before any other imports from app/
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))  # noqa: E402

import streamlit as st  # noqa: E402

from app_config import config  # noqa: E402


def main():
    """Main Streamlit application."""
    st.set_page_config(
        page_title=config.app.name,
        page_icon="📚",
        layout="wide",
    )

    # Sidebar navigation
    st.sidebar.title(config.app.name)
    st.sidebar.markdown("---")

    page = st.sidebar.radio(
        "Navigation",
        options=["📚 Documents", "💬 Chat", "🗺️ Mind Map"],
        label_visibility="collapsed",
    )

    # Route to selected page
    if page == "📚 Documents":
        from app.ui.pages.documents import render_page

        render_page()
    elif page == "💬 Chat":
        from app.ui.pages.chat import render_page

        render_page()
    elif page == "🗺️ Mind Map":
        from app.ui.pages.mindmap import render_page

        render_page()

    # Footer
    st.sidebar.markdown("---")
    st.sidebar.caption("Version 0.1.0")


if __name__ == "__main__":
    main()
