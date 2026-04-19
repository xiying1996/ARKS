"""Streamlit page for chat interface - API client version."""

import streamlit as st
from typing import Any
import requests

# API base URL - could be configured via environment variable
API_BASE = "http://localhost:8000/api"


def render_page():
    """Render the chat interface page."""
    st.title("Knowledge Base Chat")
    st.markdown("Ask questions about your uploaded documents")

    # Initialize session state
    if "session_id" not in st.session_state:
        st.session_state.session_id = None
    if "messages" not in st.session_state:
        st.session_state.messages = []

    # Helper function to call API
    def api_get(endpoint: str, params: dict[str, Any] | None = None):
        """Make GET request to API."""
        try:
            response = requests.get(f"{API_BASE}{endpoint}", params=params or {}, timeout=10)
            if response.status_code == 200:
                return response.json()
            return None
        except requests.exceptions.RequestException:
            return None

    def api_post(endpoint: str, json_data: dict[str, Any] | None = None):
        """Make POST request to API."""
        try:
            response = requests.post(f"{API_BASE}{endpoint}", json=json_data or {}, timeout=60 * 3)
            return response
        except requests.exceptions.RequestException:
            return None

    # Sidebar for session management
    with st.sidebar:
        st.subheader("Sessions")

        # List sessions from API
        sessions_data = api_get("/chat/sessions", {"limit": 100})
        sessions = sessions_data.get("sessions", []) if sessions_data else []

        # Session selector
        session_titles = {s["id"]: s["title"] for s in sessions}
        options_list = list(session_titles.keys())

        if not options_list:
            # Create a new session if none exist
            resp = api_post("/chat/sessions", {"title": "New Session"})
            if resp and resp.status_code == 200:
                new_session = resp.json()
                st.session_state.session_id = new_session["id"]
                st.session_state.messages = []
                st.rerun()
        else:
            selected_idx = 0
            if st.session_state.session_id in session_titles:
                selected_idx = options_list.index(st.session_state.session_id)

            selected_id = st.selectbox(
                "Select conversation",
                options=options_list,
                index=selected_idx,
                format_func=lambda x: session_titles.get(x, "New Chat"),
            )

            if selected_id != st.session_state.session_id:
                st.session_state.session_id = selected_id
                st.session_state.messages = []
                # Load messages for session
                session_data = api_get(f"/chat/sessions/{selected_id}")
                if session_data:
                    st.session_state.messages = session_data.get("messages", [])
                st.rerun()

            if st.button("New conversation"):
                resp = api_post("/chat/sessions", {"title": "New Session"})
                if resp and resp.status_code == 200:
                    new_session = resp.json()
                    st.session_state.session_id = new_session["id"]
                    st.session_state.messages = []
                    st.rerun()

    # Display messages
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if msg.get("quality_score"):
                st.caption(f"Quality: {msg['quality_score']:.2f}")

    # Chat input
    if prompt := st.chat_input("Ask a question..."):
        # Add user message to local state
        st.session_state.messages.append(
            {
                "role": "user",
                "content": prompt,
            }
        )

        with st.chat_message("user"):
            st.markdown(prompt)

        # Call API
        with st.spinner("Searching knowledge base..."):
            query_data = {
                "query": prompt,
                "session_id": st.session_state.session_id,
                "use_cache": True,
            }

            response = api_post("/chat/query", query_data)

            if response and response.status_code == 200:
                result = response.json()

                # Add assistant message
                st.session_state.messages.append(
                    {
                        "role": "assistant",
                        "content": result["answer"],
                        "quality_score": result.get("quality_score"),
                        "source_nodes": result.get("source_nodes", []),
                    }
                )

                with st.chat_message("assistant"):
                    st.markdown(result["answer"])
                    st.caption(f"Quality: {result.get('quality_score', 0):.2f}")

                    # Show metrics if available
                    if result.get("metrics"):
                        m = result["metrics"]
                        with st.expander("Execution details"):
                            st.write(f"**Level:** {result.get('level')}")
                            st.write(f"**Total attempts:** {m.get('total_attempts', 0)}")
                            st.write(f"**Total cost:** ${m.get('total_cost', 0):.4f}")
                            st.write(f"**Latency:** {m.get('total_latency_ms', 0):.0f}ms")

            else:
                error_msg = "抱歉，查询服务暂时不可用。请确保 FastAPI 后端正在运行。"
                st.session_state.messages.append(
                    {
                        "role": "assistant",
                        "content": error_msg,
                    }
                )
                with st.chat_message("assistant"):
                    st.error(error_msg)
                    st.caption("API Error")

    # Settings expander
    with st.expander("Settings"):
        st.write(f"**API Base:** {API_BASE}")
        if st.button("Clear conversation"):
            st.session_state.messages = []
            st.rerun()


if __name__ == "__main__":
    render_page()
