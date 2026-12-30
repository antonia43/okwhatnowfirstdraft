

def test_chat_background_covers_the_main_area_and_not_the_sidebar():
    import styles

    css = styles.chat_background_css()
    assert 'data-testid="stMain"' in css and "data:image/avif;base64," in css
    assert "stSidebar" not in css  # the sidebar keeps its own look
    assert styles.chat_background_css("data/does_not_exist.avif") == ""


def test_chat_text_box_has_no_border_so_the_send_button_stays_beside_it():
    import re
    import styles

    source = open(styles.__file__, encoding="utf-8").read()
    rules = re.findall(r'\[data-testid="stChatInput"\] textarea \{\{(.*?)\}\}', source, flags=re.S)
    assert any("border: none" in rule for rule in rules)


def test_the_chat_avatar_images_exist():
    from pathlib import Path

    from pages import chat

    for role in ("assistant", "user"):
        assert Path(chat.AVATARS[role]).is_file(), f"missing avatar image for {role}"
