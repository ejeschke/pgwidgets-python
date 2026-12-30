"""
Python-side model of the sub-windows of an MDIWidget.

A sub-window is an object of the browser, which gets a new one each time it
connects.  So the methods of the MDIWidget that change one take the content
widget (the child) instead.  What they change is kept in the options that
the child was added with: a browser that connects later shows the same.

The functions here are shared by the sync and async widget classes.
``MDI_CUSTOM_METHODS`` entries return ``self._call(...)`` so that they work
for both: the async caller awaits the coroutine it gets back.
"""

__all__ = ["MDI_CALLBACKS", "MDI_CUSTOM_METHODS", "apply_mdi_callback",
           "store_geometry"]

# Browser callbacks that report what the user did to a sub-window; the
# session listens for them on every MDIWidget.
MDI_CALLBACKS = ("window-state",)

_STATES = ("normal", "minimized", "maximized")


def _get_options(widget, child):
    """Return the options that `child` was added with, or None if it isn't
    a child of `widget`."""
    for entry in widget._children:
        if entry[0] is child:
            extra = entry[1]
            return (extra[0] if extra and isinstance(extra[0], dict) else {})
    return None


def _set_options(widget, child, **changes):
    """Change the options that `child` was added with."""
    for pos, entry in enumerate(widget._children):
        if entry[0] is child:
            options = dict(_get_options(widget, child), **changes)
            widget._children[pos] = (child, (options,) + tuple(entry[1][1:]),
                                     entry[2], entry[3])
            break


def _get_state(widget, child):
    options = _get_options(widget, child)
    return (options or {}).get("state", "normal")


def store_geometry(widget, child, state_key, value):
    """Keep the position or size of a sub-window that a browser reported.

    Not if it is minimized or maximized: the options have the geometry to go
    back to.

    Parameters
    ----------
    widget : Widget
        The MDIWidget

    child : Widget
        The content of the sub-window

    state_key : str
        "position" or "size"

    value : tuple of int
        (x, y) or (width, height)
    """
    if _get_state(widget, child) != "normal":
        return
    names = ("x", "y") if state_key == "position" else ("width", "height")
    _set_options(widget, child, **dict(zip(names, value)))


def apply_mdi_callback(session, wid, action, args):
    """Update the model for a sub-window that the user minimized, maximized
    or restored, and tell the session's other browsers.

    `action` is one of :data:`MDI_CALLBACKS`; `args` are the callback's
    arguments, still in wire form.
    """
    widget = session._widget_map.get(wid)
    if (widget is None or widget._js_class != "MDIWidget" or len(args) < 2):
        return
    child, state = session._resolve_return(args[0]), args[1]
    if _get_options(widget, child) is None:
        return
    _set_options(widget, child, state=state)
    session._push(wid, "set_child_state", {"__wid__": child._wid}, state)


# --- methods for the MDIWidget classes ---

def _mdi_move_child(self, child, x, y):
    """move_child(child, x, y): move the sub-window of `child`.  A
    maximized one is restored first."""
    state = _get_state(self, child)
    if state != "minimized":
        _set_options(self, child, x=x, y=y, state="normal")
    return self._call("move_child", child, x, y)


def _mdi_resize_child(self, child, width, height):
    """resize_child(child, width, height): resize the sub-window of
    `child`.  A minimized or maximized one is restored first."""
    _set_options(self, child, width=width, height=height, state="normal")
    return self._call("resize_child", child, width, height)


def _mdi_set_child_state(self, child, state):
    """set_child_state(child, state): make the sub-window of `child`
    'normal', 'minimized' or 'maximized'."""
    if state not in _STATES:
        raise ValueError(f"state should be one of {_STATES}: {state!r}")
    _set_options(self, child, state=state)
    return self._call("set_child_state", child, state)


def _mdi_get_child_state(self, child):
    """get_child_state(child) -> 'normal', 'minimized' or 'maximized'"""
    return _get_state(self, child)


def _mdi_arrange(method_name):
    def method(self):
        for entry in list(self._children):
            if _get_state(self, entry[0]) != "normal":
                _set_options(self, entry[0], state="normal")
        return self._call(method_name)
    method.__name__ = method_name
    method.__doc__ = f"{method_name}()"
    return method


MDI_CUSTOM_METHODS = {
    ("MDIWidget", "move_child"): _mdi_move_child,
    ("MDIWidget", "resize_child"): _mdi_resize_child,
    ("MDIWidget", "set_child_state"): _mdi_set_child_state,
    ("MDIWidget", "get_child_state"): _mdi_get_child_state,
    ("MDIWidget", "cascade_windows"): _mdi_arrange("cascade_windows"),
    ("MDIWidget", "tile_windows"): _mdi_arrange("tile_windows"),
}
