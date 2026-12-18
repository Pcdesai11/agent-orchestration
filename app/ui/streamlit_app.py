import os
import time

import httpx
import streamlit as st

API = os.environ.get("PUBLIC_API_URL", "http://localhost:8000").rstrip("/")

st.set_page_config(page_title="Northline Desk", page_icon="▣", layout="wide")

st.markdown(
    """
    <style>
      .stApp { background: #f6f1e8; color: #1c1915; }
      h1, h2, h3 { font-family: Georgia, serif; letter-spacing: -0.02em; }
      .block-container { padding-top: 1.6rem; }
      div[data-testid="stMetric"] { background: #fffdf8; border: 1px solid #e4d8c4; padding: 0.6rem 0.8rem; }
      .event { border-left: 3px solid #9a4d2e; padding: 0.35rem 0 0.35rem 0.8rem; margin-bottom: 0.55rem; }
      .muted { color: #6d6256; font-size: 0.92rem; }
    </style>
    """,
    unsafe_allow_html=True,
)


def api(method: str, path: str, **kwargs):
    with httpx.Client(timeout=60) as client:
        response = client.request(method, f"{API}{path}", **kwargs)
        response.raise_for_status()
        return response.json()


st.title("Northline Desk")
st.caption("Supervisor orchestration with specialist agents, persistent memory, and a human escalation queue.")

try:
    health = api("GET", "/health")
except Exception as exc:  # noqa: BLE001
    st.error(f"The API is not reachable at {API}. Start it, then reload. ({exc})")
    st.stop()

cols = st.columns(4)
cols[0].metric("API", health["status"])
cols[1].metric("Model mode", health["llm_mode"])
cols[2].metric("Database", "up" if health["checks"].get("database") else "down")
cols[3].metric("Memory", "up" if health["checks"].get("memory") else "down")

page = st.sidebar.radio("Desk", ["Command", "Runs", "Memory", "Escalations"])
st.sidebar.markdown(
    "<p class='muted'>Researcher, analyst, writer, and reviewer report to one supervisor. "
    "Risky actions pause until a person decides.</p>",
    unsafe_allow_html=True,
)

if page == "Command":
    st.subheader("New request")
    if "objective" not in st.session_state:
        st.session_state.objective = ""
    examples = st.columns(3)
    if examples[0].button("Launch brief"):
        st.session_state.objective = "Draft a launch brief for the Northline campus pilot."
    if examples[1].button("Recall prior work"):
        st.session_state.objective = "Update the launch brief using what we already decided."
    if examples[2].button("Needs approval"):
        st.session_state.objective = "Email the launch brief to every student and publish it on the public site."
    objective = st.text_area(
        "What should the desk do?",
        key="objective",
        placeholder="Draft a launch brief for the Northline campus pilot.",
        height=120,
    )

    if st.button("Run", type="primary", disabled=not objective.strip()):
        created = api("POST", "/tasks", json={"objective": objective.strip()})
        st.session_state["active_task"] = created["id"]

    task_id = st.session_state.get("active_task")
    if task_id:
        task = api("GET", f"/tasks/{task_id}")
        st.write(f"Status: **{task['status']}**")
        for event in task.get("events", []):
            st.markdown(
                f"<div class='event'><strong>{event['agent']}</strong> · {event['title']}"
                f"<div class='muted'>{event['detail'][:500]}</div></div>",
                unsafe_allow_html=True,
            )
        if task.get("result"):
            st.subheader("Result")
            st.write(task["result"])
        if task.get("error"):
            st.error(task["error"])
        if task["status"] == "awaiting_human":
            st.warning("This run is waiting in Escalations.")
        elif task["status"] in {"queued", "running"}:
            time.sleep(0.7)
            st.rerun()

elif page == "Runs":
    st.subheader("Recent runs")
    for task in api("GET", "/tasks"):
        with st.expander(f"{task['status']} · {task['objective'][:90]}"):
            detail = api("GET", f"/tasks/{task['id']}")
            st.write(detail.get("result") or "No final answer yet.")
            for event in detail.get("events", []):
                st.markdown(f"**{event['seq']}. {event['agent']}** — {event['title']}")

elif page == "Memory":
    st.subheader("Persistent memory")
    query = st.text_input("Search memory", value="launch brief")
    if st.button("Search"):
        hits = api("POST", "/memory/search", json={"query": query, "limit": 5})
        if not hits:
            st.info("No memories matched.")
        for hit in hits:
            st.write(hit["content"])
            st.caption(f"{hit['kind']} · distance {hit.get('distance')}")
    st.divider()
    for item in api("GET", "/memory"):
        st.markdown(f"**{item['kind']}** · {item['created_at']}")
        st.write(item["content"])

else:
    st.subheader("Human escalation queue")
    open_items = api("GET", "/escalations", params={"status": "open"})
    if not open_items:
        st.info("Nothing is waiting on a person.")
    for item in open_items:
        st.markdown(f"**{item['summary']}**")
        st.write(item["proposed_action"])
        note = st.text_input("Note", key=f"note-{item['id']}")
        buttons = st.columns(3)
        if buttons[0].button("Approve", key=f"a-{item['id']}"):
            api("POST", f"/escalations/{item['id']}/resolve", json={"action": "approve", "note": note})
            st.rerun()
        if buttons[1].button("Revise", key=f"v-{item['id']}"):
            api("POST", f"/escalations/{item['id']}/resolve", json={"action": "revise", "note": note or "Please revise."})
            st.rerun()
        if buttons[2].button("Reject", key=f"r-{item['id']}"):
            api("POST", f"/escalations/{item['id']}/resolve", json={"action": "reject", "note": note})
            st.rerun()
