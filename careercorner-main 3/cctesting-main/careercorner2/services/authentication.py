import os
import re
from datetime import datetime, timezone

import streamlit as st
from dotenv import load_dotenv
from werkzeug.security import check_password_hash, generate_password_hash

from utils.db import IntegrityError, connect

load_dotenv()

MIN_PASSWORD_LENGTH = 8
# Stored instead of a password hash for accounts made with Google. It is not a hash, so no password matches it.
NO_PASSWORD = "google-sign-in-only"
# Google accounts made before 30 Dec 2026 were stored with this fixed password, so it must never open an account.
_OLD_GOOGLE_PASSWORD = "google_oauth_placeholder"


def get_user_by_username(conn, username):
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE username = ? OR email = ?", (username.lower(), username.lower()))
    row = cur.fetchone()
    if row:
        return {
            "id": row[0], "username": row[1], "display_name": row[2],
            "email": row[3], "password_hash": row[4]
        }
    return None

def create_user(conn, username, display_name, email, password):
    """Add an account. password None means the student signs in with Google only."""
    try:
        pw_hash = NO_PASSWORD if password is None else generate_password_hash(password)
        now_utc = datetime.now(timezone.utc).isoformat()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO users (username, display_name, email, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
            (username.lower(), display_name, email.lower(), pw_hash, now_utc)
        )
        conn.commit()
        return True
    except IntegrityError:
        return False

def password_matches(user, password):
    """True when this password opens this account. A Google-only account has no password that works."""
    if not user or not password or password == _OLD_GOOGLE_PASSWORD:
        return False
    return check_password_hash(user["password_hash"], password)


def registration_problem(display_name, username, email, password, confirm):
    """What is wrong with a registration, in words for the student, or None when it is fine."""
    if not re.match(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", email):
        return "Invalid email"
    if not display_name.strip() or not username:
        return "Name and username required"
    if "@" in username and username != email:  # otherwise someone could sit on another student's email
        return "The username can't be someone else's email"
    if len(password.strip()) < MIN_PASSWORD_LENGTH or password == _OLD_GOOGLE_PASSWORD:
        return f"Choose a password with at least {MIN_PASSWORD_LENGTH} characters"
    if password != confirm:
        return "Passwords don't match"
    return None


def login_ui():
    st.subheader("Login")
    username = st.text_input("Username/Email", key="login_username").strip().lower()
    password = st.text_input("Password", type="password", key="login_password")

    if st.button("Login"):
        with connect() as conn:
            user = get_user_by_username(conn, username)
        if password_matches(user, password):
            st.session_state.logged_in = True
            st.session_state.username = user["email"]
            st.session_state.user_display_name = user["display_name"]
            st.session_state.user = user
            st.success(f"Welcome back, {user['display_name']}!")
            st.rerun()
        else:
            st.error("Invalid username or password. If you registered with Google, use the Google button.")

    return st.session_state.get("logged_in", False)

def register_ui():
    st.subheader("Register")
    display_name = st.text_input("Full name")
    username = st.text_input("Username", key="reg_username").strip().lower()
    email = st.text_input("Email", key="reg_email").strip().lower()
    password = st.text_input("Password", type="password", key="reg_password")
    confirm_pw = st.text_input("Confirm Password", type="password", key="reg_confirm")

    if st.button("Create Account"):
        problem = registration_problem(display_name, username, email, password, confirm_pw)
        if problem:
            st.error(problem)
            return
        with connect() as conn:
            created = create_user(conn, username, display_name, email, password)
        if created:
            st.success("Account created! Please login.")
        else:
            st.error("Username/email exists")


def google_login_button():
    GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")
    if not GOOGLE_CLIENT_ID:
        st.info("Google login: Add GOOGLE_CLIENT_ID to .env")
        return
    
    redirect_uri = get_redirect_uri()
    
    auth_url = (
        f"https://accounts.google.com/o/oauth2/v2/auth?"
        f"client_id={GOOGLE_CLIENT_ID}&"
        f"redirect_uri={redirect_uri}&"
        f"response_type=code&"
        f"scope=openid%20email%20profile"
    )
    
    st.link_button("Sign in with Google", auth_url)

def get_redirect_uri():
    """Get the correct redirect URI for current environment"""
    # If REDIRECT_URI is explicitly set (in Streamlit secrets), use it
    redirect_from_env = os.getenv("REDIRECT_URI")
    if redirect_from_env:
        return redirect_from_env
    
    # Otherwise, try to detect environment
    is_cloud = (
        os.getenv("STREAMLIT_SHARING_MODE") == "1" or 
        os.getenv("STREAMLIT_RUNTIME_ENV") == "cloud" or
        "streamlit.app" in os.getenv("HOSTNAME", "")
    )
    
    if is_cloud:
        return "https://okwhatnowtesting1.streamlit.app"
    else:
        return "http://localhost:8501"
