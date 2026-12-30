"""The chat page: one conversation that can use every ability.

All the thinking lives in services/chat_engine.py. This page only draws the conversation,
the map for university searches, and the buttons.
"""
import base64
import uuid
import json
import traceback
import zlib
from pathlib import Path

import folium
import streamlit as st
from streamlit_folium import st_folium

from services import chat_engine, chat_functions
from services import chat_helpers as h
from services.langfuse_helper import get_user_id
from styles import apply_chat_background
from utils import database
from utils.privacy import AI_NOTICE, LOGGING_NOTICE
from utils.gemini_key import get_gemini_api_key

# Pixel-art avatars next to the messages (made for this app, saved in data/).
AVATARS = {
    "assistant": str(Path(__file__).resolve().parent.parent / "data" / "avatar_assistant.png"),
    "user": str(Path(__file__).resolve().parent.parent / "data" / "avatar_user.png"),
}

ADAPTER = None  # tests put a fake model here
ACCEPTED_FILES = ["png", "jpg", "jpeg", "pdf"]
MIME_BY_SUFFIX = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "pdf": "application/pdf"}
OPENING = {"role": "assistant", "content": chat_engine.OPENING_MESSAGE, "opening": True}
LEGEND = "Pin colours: green = safe, yellow = target, red = reach, grey = no grade or no cut-off to compare."


# ---- state ---------------------------------------------------------------------

# The welcome title: a pixel font close to the logo's, typed one letter at a time, with a purple
# underscore that follows the typing and then keeps blinking. Each letter is its own span so the timing
# is exact even though the font is not monospace.
WELCOME_TITLE = "Welcome to Okay, now what?"
LETTER_SECONDS = 0.09


def _welcome_html():
    letters = "".join(
        f'<span class="l" style="--i:{i}" aria-hidden="true">{"&nbsp;" if ch == " " else ch}</span>'
        for i, ch in enumerate(WELCOME_TITLE)
    )
    return f"""
<style>
.welcome-title {{
    font-family: 'Pixelify Sans', monospace !important;
    font-size: clamp(2rem, 4.8vw, 3.6rem);
    color: #FFFFFF;
    line-height: 1.25;
    margin: 0.25rem 0 0.75rem 0;
    white-space: nowrap;
}}
.welcome-title .l {{
    font-family: 'Pixelify Sans', monospace !important;  /* the global p, span, div rule would use Barlow */
    position: relative;
    display: inline-block;
    opacity: 0;
    animation: welcome-show 0.1s linear forwards;
    animation-delay: calc(var(--i) * {LETTER_SECONDS}s);
}}
.welcome-title .l::after {{
    content: "_";
    position: absolute;
    left: 100%;
    top: 0;
    color: #A855F7;
    opacity: 0;
    animation: welcome-cursor {LETTER_SECONDS}s linear forwards;
    animation-delay: calc(var(--i) * {LETTER_SECONDS}s);
}}
.welcome-title .l:last-child::after {{
    animation: welcome-blink 0.9s step-end infinite;
    animation-delay: calc(var(--i) * {LETTER_SECONDS}s);
}}
@keyframes welcome-show {{ 0% {{ opacity: 0; }} 10% {{ opacity: 1; }} 100% {{ opacity: 1; }} }}
@keyframes welcome-cursor {{ 0% {{ opacity: 1; }} 85% {{ opacity: 1; }} 100% {{ opacity: 0; }} }}
@keyframes welcome-blink {{ 0% {{ opacity: 1; }} 50% {{ opacity: 0; }} }}
@media (prefers-reduced-motion: reduce) {{
    .welcome-title .l {{ animation: none; opacity: 1; }}
    .welcome-title .l::after {{ animation: none; }}
    .welcome-title .l:last-child::after {{ opacity: 1; }}
}}
</style>
<div class="welcome-title" role="heading" aria-level="1" aria-label="{WELCOME_TITLE}">{letters}</div>
"""


WELCOME_HTML = _welcome_html()


def start_new_chat():
    """Forget the current conversation and begin a fresh one."""
    for key in ("chat_messages", "chat_session", "conversation_id", "chat_tag", "chat_first", "saved_pins"):
        st.session_state.pop(key, None)


def _init():
    ss = st.session_state
    ss.setdefault("chat_session", {})
    ss.chat_session.setdefault("trace_session", uuid.uuid4().hex)
    ss.setdefault("conversation_id", None)
    ss.setdefault("chat_tag", h.GENERAL)
    ss.setdefault("chat_first", "")
    ss.setdefault("upload_round", 0)
    if "chat_messages" not in ss:
        ss.chat_messages = [dict(OPENING)]


def open_conversation(conversation_id, user_id):
    """Load an earlier chat from the database so the student can carry on."""
    ss = st.session_state
    title = next((c["title"] for c in database.get_conversations(user_id) if c["id"] == conversation_id), "")
    tag, text = h.split_title(title)
    messages = database.get_messages(conversation_id, user_id)
    ss.chat_messages = [dict(OPENING)]
    for m in messages:
        body, events = _split_maps(m["content"]) if m["role"] == "assistant" else (m["content"], [])
        ss.chat_messages.append({"role": m["role"], "content": body, "events": events})
    ss.chat_session = {}
    ss.conversation_id = conversation_id
    ss.chat_tag = tag
    ss.chat_first = text


MAP_MARK = "<!--map:"
SRC_MARK = "<!--src:"


def _with_maps(answer, events):
    """The answer plus a hidden copy of any map result, so a reopened chat shows its map again."""
    out = answer
    for event in events or []:
        result = event.get("result") or {}
        if event.get("ok") and result.get("display") == "map":
            blob = base64.b64encode(zlib.compress(json.dumps(result).encode("utf-8"))).decode("ascii")
            out += f"\n{MAP_MARK}{blob}-->"
    sources = h.sources_for(events)
    if sources:
        out += f"\n{SRC_MARK}{json.dumps(sources, ensure_ascii=True)}-->"
    return out


def _split_maps(content):
    """The visible text of a stored message and the map results hidden in it."""
    events = []
    while SRC_MARK in content:
        start = content.index(SRC_MARK)
        end = content.find("-->", start)
        if end == -1:
            break
        try:
            events.append({"sources": json.loads(content[start + len(SRC_MARK):end])})
        except Exception:
            pass
        content = content[:start].rstrip() + content[end + 3:]
    while MAP_MARK in content:
        start = content.index(MAP_MARK)
        end = content.find("-->", start)
        if end == -1:
            break
        try:
            result = json.loads(zlib.decompress(base64.b64decode(content[start + len(MAP_MARK):end])))
            events.append({"ok": True, "result": result})
        except Exception:
            pass
        content = content[:start].rstrip() + content[end + 3:]
    return content, events


def _saved_pins(user_id):
    ss = st.session_state
    if "saved_pins" not in ss:
        pins = set()
        if not chat_functions.is_guest(user_id):
            try:
                saved = database.get_saved_universities(user_id)
            except database.DatabaseReadError:
                return pins  # not remembered, so the next click tries again
            pins.update((uni.get("name", ""), uni.get("program_name", "")) for uni in saved)
        ss.saved_pins = pins
    return ss.saved_pins


# ---- the map and the program cards ---------------------------------------------

def _save_pin(user_id, course_code, institution_name, program_name):
    out = chat_functions.call_function(
        "save_university", {"course_code": course_code, "institution_name": institution_name}, user_id)
    result = out.get("result") or {}
    if out.get("ok") and (result.get("saved") or result.get("already_saved")):
        _saved_pins(user_id).add((institution_name, program_name))
        st.toast("Saved. You can find it under Saved.")
    else:
        st.toast(out.get("error") or result.get("error") or "That could not be saved.")


def _trend_text(uni):
    """How this year's cut-off moved against 2025, for the program card."""
    change = uni.get("trend_change_200")
    if change is None or not uni.get("previous_grade_200"):
        return ""
    arrow = "▲" if change > 0 else "▼" if change < 0 else "="
    word = "harder" if change > 0 else "easier" if change < 0 else "same"
    return f"  \nvs 2025: {arrow} {abs(change):.1f}/200 ({word})"


def _program_card(key, uni, user_id):
    guest = chat_functions.is_guest(user_id)
    pins = _saved_pins(user_id)
    saved = (uni["institution_name"], uni["program_name"]) in pins
    left, right = st.columns([4, 1])
    chance = h.CHANCE_WORDS.get(uni.get("chance"), "")
    with left:
        st.markdown(f"**{uni['institution_name']}**  \n{uni['program_name']} · {uni.get('region', '')}  \n"
                    f"Last placed: {h.grade_text(uni)}" + (f" · **{chance}**" if chance else "") + _trend_text(uni))
    with right:
        if guest:
            st.caption("Log in to save")
        else:
            st.button("Saved" if saved else "Save", key=f"save_{key}", disabled=saved, width="stretch",
                      on_click=_save_pin,
                      args=(user_id, uni["course_code"], uni["institution_name"], uni["program_name"]))


def _set_map_open(open_key, value):
    st.session_state[open_key] = value


def _render_map(key, result, user_id):
    universities = result.get("universities", [])
    if not universities:
        st.info(result.get("message") or "No programs found.")
        return
    # The map stays behind a button unless the student asked to see programs (the model sets map_open).
    open_key = f"mapopen_{key}"
    if open_key not in st.session_state:
        st.session_state[open_key] = bool(result.get("map_open"))
    count = len(universities)
    if not st.session_state[open_key]:
        st.button(f"Show on map ({count} program{'s' if count != 1 else ''})", key=f"mapbtn_{key}",
                  on_click=_set_map_open, args=(open_key, True))
        return
    st.button("Hide map", key=f"maphide_{key}", on_click=_set_map_open, args=(open_key, False))
    points = h.map_points(result)
    caption = f"Showing {result.get('shown', len(universities))} of {result.get('total_found', len(universities))} programs."
    if result.get("grade_used_200") is not None:
        caption += f" Compared with your grade of {result['grade_used_200']:.1f}/200. {LEGEND}"
    st.caption(caption)

    clicked = None
    if points:
        fmap = folium.Map(location=[39.5, -8.0], zoom_start=6)
        for p in points:
            popup = (f"<div style='min-width:200px'><b>{p['institution_name']}</b><br>{p['program_name']}<br>"
                     f"Last placed: {h.grade_text(p)}</div>")
            folium.CircleMarker(
                [p["lat"], p["lon"]], radius=9, color="#ffffff", weight=2, fill=True,
                fill_color=p["hex"], fill_opacity=0.95, tooltip=h.pin_label(p),
                popup=folium.Popup(popup, max_width=300),
            ).add_to(fmap)
        out = st_folium(fmap, use_container_width=True, height=420, returned_objects=["last_object_clicked_tooltip"],
                        key=f"map_{key}")
        clicked = (out or {}).get("last_object_clicked_tooltip")
    else:
        st.info("None of these programs have a map position yet, so they are listed below.")
    if result.get("without_map_pin"):
        st.caption(f"{result['without_map_pin']} program(s) have no map position and are only in the list.")

    selected = next((u for u in universities if h.pin_label(u) == clicked), None)
    if selected:
        st.markdown("**Selected on the map**")
        _program_card(f"{key}_sel", selected, user_id)
    with st.expander(f"All {len(universities)} programs"):
        for i, uni in enumerate(universities):
            _program_card(f"{key}_{i}", uni, user_id)


def _render_message(index, message, user_id, is_last=False):
    with st.chat_message(message["role"], avatar=AVATARS.get(message["role"])):
        if message.get("file"):
            st.caption(f"Attached: {message['file']}")
        st.markdown(message["content"])
        for j, event in enumerate(message.get("events", [])):
            result = event.get("result") or {}
            if event.get("ok") and result.get("display") == "map":
                _render_map(f"{index}_{j}", result, user_id)
        if message["role"] == "assistant" and not message.get("opening"):
            line = h.sources_line(h.sources_for(message.get("events", [])))
            if line:
                st.caption(line)
            used = h.functions_line(message.get("events", []))
            if used:
                st.caption(used)
            if is_last:
                buttons = h.follow_up_buttons(message.get("events", []))
                if buttons:
                    columns = st.columns(len(buttons))
                    for column, (label, shown, detail) in zip(columns, buttons):
                        if column.button(label, key=f"follow_{index}_{label}", width="stretch"):
                            st.session_state.pending_prompt = {"show": shown, "send": f"{shown} {detail}"}
                            st.rerun()


# ---- saving the conversation -----------------------------------------------------

def _persist(user_id, prompt, answer, events):
    """Keep the conversation for logged-in students. Guests' chats only live in this session."""
    ss = st.session_state
    if chat_functions.is_guest(user_id):
        return
    previous = ss.chat_tag
    ss.chat_tag = h.conversation_tag(events, ss.chat_tag)
    if ss.conversation_id is None:
        ss.chat_first = prompt
        ss.conversation_id = database.create_conversation(user_id, h.make_title(ss.chat_tag, prompt))
    elif ss.chat_tag != previous:
        database.rename_conversation(ss.conversation_id, user_id, h.make_title(ss.chat_tag, ss.chat_first))
    if ss.conversation_id:
        database.add_message(ss.conversation_id, user_id, "user", prompt)
        database.add_message(ss.conversation_id, user_id, "assistant", _with_maps(answer, events))


def _adapter():
    if ADAPTER is not None:
        return ADAPTER
    return _real_adapter(get_gemini_api_key(), chat_engine.MODEL_NAME)


@st.cache_resource
def _real_adapter(api_key, model):
    return chat_engine.GeminiAdapter(api_key, model)


# ---- the page ----------------------------------------------------------------------

def render_chat():
    _init()
    apply_chat_background()  # the picture behind the chat; the sidebar is not touched
    ss = st.session_state
    user_id = get_user_id()
    guest = chat_functions.is_guest(user_id)

    pending = ss.pop("pending_open", None)
    if pending is not None and not guest:
        try:
            open_conversation(pending, user_id)
        except database.DatabaseReadError as exc:
            st.error(str(exc))

    st.markdown(WELCOME_HTML, unsafe_allow_html=True)
    st.caption(AI_NOTICE + " " + LOGGING_NOTICE + " See the Privacy page.")
    if guest:
        st.caption("You're chatting as a guest. Log in or register to save your results and chats.")

    for i, message in enumerate(ss.chat_messages):
        _render_message(i, message, user_id, is_last=(i == len(ss.chat_messages) - 1))

    if ADAPTER is None and not get_gemini_api_key():
        st.error("The AI is not set up yet: the Gemini API key is missing from the app's secrets.")
        return

    # The + in the chat box attaches files (one or several) to the message that is sent with them.
    entry = st.chat_input("Ask me anything about studying in Portugal, or attach your grades with the +",
                          accept_file="multiple", file_type=ACCEPTED_FILES)
    prompt = (entry.text or "").strip() if entry else ""
    attached = list(entry.files) if entry else []
    if attached and not prompt:
        prompt = "Here are my grades."
    send = prompt
    if not prompt:
        follow = ss.pop("pending_prompt", None)
        if not follow:
            return
        prompt, send = follow["show"], follow["send"]

    images, file_names = [], []
    for upload in attached:
        suffix = upload.name.rsplit(".", 1)[-1].lower()
        images.append({"bytes": upload.getvalue(), "mime": upload.type or MIME_BY_SUFFIX.get(suffix, "image/png")})
        file_names.append(upload.name)

    history = [{"role": m["role"], "content": m["content"]} for m in ss.chat_messages if not m.get("opening")]
    with st.chat_message("user", avatar=AVATARS["user"]):
        if file_names:
            st.caption("Attached: " + ", ".join(file_names))
        st.markdown(prompt)
    with st.chat_message("assistant", avatar=AVATARS["assistant"]):
        with st.spinner("Thinking..."):
            try:
                out = chat_engine.run_turn(_adapter(), history, send, user_id, ss.chat_session, images=images)
            except Exception:
                traceback.print_exc()
                out = {"text": "I couldn't reach the AI just now. Please try again in a moment.", "events": []}

    ss.chat_messages.append({"role": "user", "content": prompt, "file": ", ".join(file_names)})
    ss.chat_messages.append({"role": "assistant", "content": out["text"], "events": out["events"]})
    _persist(user_id, prompt, out["text"], out["events"])
    st.rerun()
