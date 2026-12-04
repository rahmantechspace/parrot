"""Writing styles: which one applies to the app in front, and what to call that app."""


def match_persona(personas, ctx):
    """The first enabled persona for this app (AppContext), or - in a browser - for the tab title."""
    title = (ctx.title or "").lower()
    for p in personas:
        if p.get("enabled", True) and any(ctx.matches(a) for a in p.get("apps", [])):
            return p
    if ctx.is_browser():
        for p in personas:
            if p.get("enabled", True) and any(t.lower() in title for t in p.get("titles", []) if t):
                return p
    return None
