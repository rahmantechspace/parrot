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


def app_label(ctx_or_process):
    """Friendly app name from an AppContext or a stored process/app key."""
    from parrot.apps import AppContext, label_for
    if isinstance(ctx_or_process, AppContext):
        return ctx_or_process.label
    return label_for(ctx_or_process or "app")
