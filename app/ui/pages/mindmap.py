"""Streamlit page for mind map visualization"""

import streamlit as st

from app.services.mindmap_service import MindMapService
from app.storage.database import init_db


def render_page():
    """Render the mind map viewer page."""
    st.title("🗺️ Mind Map Viewer")
    st.markdown("Visualize the structure of your documents")

    # Initialize services
    if "mindmap_service" not in st.session_state:
        db = init_db()
        st.session_state.mindmap_service = MindMapService(db)

    # Document selector
    st.subheader("Select Document")

    # TODO: Get list of indexed documents
    # For now, show placeholder
    st.info("📋 Connect to DocumentService to see indexed documents here.")

    # Preview section
    st.divider()
    st.subheader("Preview")

    # Placeholder mind map
    with st.container():
        st.markdown(
            """
            ```mermaid
            graph TD
                A[Document] --> B[Chapter 1]
                A --> C[Chapter 2]
                A --> D[Chapter 3]
                B --> E[Section 1.1]
                B --> F[Section 1.2]
                C --> G[Section 2.1]
                D --> H[Section 3.1]
            ```
            """
        )

    # Settings expander
    with st.expander("⚙️ Mind Map Settings"):
        col1, col2, col3 = st.columns(3)

        with col1:
            _max_depth = st.slider(
                "Max depth",
                min_value=1,
                max_value=6,
                value=4,
                help="Maximum tree depth to display",
            )
        with col2:
            _max_nodes = st.slider(
                "Max nodes per level",
                min_value=5,
                max_value=50,
                value=20,
                help="Maximum nodes to show at each level",
            )
        with col3:
            _min_content = st.slider(
                "Min content length",
                min_value=10,
                max_value=200,
                value=50,
                help="Minimum character length for node content",
            )

    # Mermaid code section
    st.divider()
    st.subheader("Mermaid Code")

    st.markdown(
        """
        Copy the code below and paste it into any Markdown viewer that supports Mermaid:

        ```mermaid
        graph TD
            A[Document Root] --> B[Chapter 1]
            A --> C[Chapter 2]
            B --> D[Section 1.1]
            B --> E[Section 1.2]
            C --> F[Section 2.1]
            C --> G[Section 2.2]
        ```
        """
    )

    # Tips
    with st.expander("💡 Tips"):
        st.markdown(
            """
            - **Depth**: Deeper trees show more detail but may be harder to read
            - **Nodes**: Fewer nodes per level keeps the visualization cleaner
            - **Content**: Nodes with more content are prioritized
            - **Tools**: Use [Mermaid Live Editor](https://mermaid.live) to preview and customize
            """
        )


if __name__ == "__main__":
    render_page()
