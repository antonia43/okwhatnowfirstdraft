"""Small helpers shared by the pages: who the signed-in student is."""
import streamlit as st


def get_user_id():
    """One id per student: the lowercase email, so password and Google login share the same account."""
    user = st.session_state.get("user") or {}
    uid = (
        st.session_state.get("user_id")
        or user.get("email")
        or st.session_state.get("username")
        or user.get("display_name")
        or "anonymous"
    )
    return str(uid).strip().lower()
