"""The Privacy page: what is kept, who sees it, and the delete-my-data button."""
import traceback

import streamlit as st

from services import chat_functions
from services.langfuse_helper import get_user_id
from utils import privacy


def render_privacy(on_deleted=None):
    user_id = get_user_id()
    st.header("Privacy")
    st.markdown(privacy.PRIVACY_NOTICE)

    if chat_functions.is_guest(user_id):
        st.info("You're a guest, so there is no account or saved data to delete. Your messages are still logged "
                "without an id, as described above.")
        return

    st.subheader("Delete my account and data")
    st.warning("This permanently deletes your account, saved items and chats. It cannot be undone.")
    round_ = st.session_state.get("delete_round", 0)  # a new box after a deletion, so DELETE is never left filled in
    confirm = st.text_input("Type DELETE to confirm", key=f"delete_confirm_{round_}")
    if st.button("Delete my account and data", type="primary", disabled=confirm.strip() != "DELETE"):
        try:
            result = privacy.delete_account_data(user_id)
        except Exception as exc:
            traceback.print_exc()  # the full error goes to the app logs
            st.error("Something went wrong and nothing was confirmed as deleted. Please try again.")
            st.caption(f"Error: {type(exc).__name__}: {str(exc)[:160]}")
            return
        if not result["ok"]:
            st.error("This account cannot be deleted from here.")
            return
        traces = result["traces"]
        st.session_state["deleted_notice"] = (
            "Your account and data were deleted." if traces["ok"] else
            "Your account and data were deleted, but we could not remove your conversation logs automatically. "
            "Contact us and we will remove them by hand. "
            f"(Technical detail: {str(traces.get('detail', ''))[:180]})")
        if not traces["ok"]:
            print("Langfuse trace deletion failed:", traces.get("detail"))
        st.session_state["delete_round"] = round_ + 1
        if on_deleted:
            on_deleted()
        st.rerun()
