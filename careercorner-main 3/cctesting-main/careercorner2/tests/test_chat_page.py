

def test_chat_background_covers_the_main_area_and_not_the_sidebar():
    import styles

    css = styles.chat_background_css()
    assert 'data-testid="stMain"' in css and "data:image/avif;base64," in css
    assert "stSidebar" not in css  # the sidebar keeps its own look
    assert styles.chat_background_css("data/does_not_exist.avif") == ""
