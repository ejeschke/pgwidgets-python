"""
Python-side model of widget state that depends on more than the last call.

The generated setters keep the last value that was set.  For some widgets
that isn't what the browser ends up with: a value is kept within limits,
selecting a radio button deselects another one, a widget added to a grid
takes the place of the one that is in the cell.  The functions here follow
what the browser does, so that the getters give the right answer and a
browser that connects later shows the same.

They are shared by the sync and async widget classes.  Those in
``STATE_CUSTOM_METHODS`` return ``self._call(...)`` so that they work for
both: the async caller awaits the coroutine it gets back.
"""

import math

__all__ = ["STATE_CUSTOM_METHODS", "delete_item", "settle_callback",
           "settle_items", "store_setter_state"]

# Limits and value that the browser uses if none are given (the value is
# the minimum if None): js_class -> (min, max, value)
_NUMERIC_DEFAULTS = {
    "SpinBox": (0, 99, None),
    "Slider": (0, 100, 50),
    "Dial": (0, 100, 50),
}

_INDEXED_CONTAINERS = {"TabWidget", "StackWidget", "MDIWidget"}


def _is_widget(obj):
    return hasattr(obj, "_wid") and hasattr(obj, "_children")


def _first(*values):
    """Return the first of `values` that isn't None."""
    for value in values:
        if value is not None:
            return value
    return None


# --- SpinBox, Slider and Dial ---

def _get_limits(widget):
    """Return the (min, max, step) of a widget with a numeric value."""
    state = widget._state
    lo, hi, _ = _NUMERIC_DEFAULTS[widget._js_class]
    limits = tuple(state.get("limits") or ()) + (None, None, None)
    return (_first(limits[0], state.get("min"), lo),
            _first(limits[1], state.get("max"), hi),
            _first(limits[2], state.get("step"), 1))


def _get_dial_stops(widget, lo, hi):
    """Return the only values that a Dial goes to, sorted; empty if there
    is no such restriction."""
    if widget._js_class != "Dial" or not widget._state.get("marks_only"):
        return []
    values = [mark[0] if isinstance(mark, (tuple, list)) else mark
              for mark in widget._state.get("marks") or []]
    return sorted(value for value in values if lo <= value <= hi)


def _limit_value(widget, value):
    """Return `value` as the browser changes it: within the limits, and
    rounded according to the data type (and the step, for a Slider)."""
    lo, hi, step = _get_limits(widget)
    stops = _get_dial_stops(widget, lo, hi)
    if stops:
        # (the first of those that are equally close)
        return min(stops, key=lambda stop: abs(stop - value))
    value = min(hi, max(lo, value))
    if widget._js_class == "Slider" and step > 0:
        # an <input type="range"> only takes values that are on a step
        num = math.floor((value - lo) / step + 0.5)
        if lo + num * step > hi:
            num -= 1
        value = lo + num * step
    if _first(widget._state.get("dtype"), "int") == "int":
        return int(math.floor(value + 0.5))
    if isinstance(value, float):
        # without the error of calculating with e.g. 0.1
        value = float(f"{value:.15g}")
    return value


def _numeric_get_value(self):
    """get_value() -> the value, within the limits"""
    default = _first(_NUMERIC_DEFAULTS[self._js_class][2],
                     _get_limits(self)[0])
    return _limit_value(self, _first(self._state.get("value"), default))


# --- RadioButton ---

def _get_radio_group(widget):
    """Return the first RadioButton of the group that `widget` is in."""
    while True:
        owner = widget._constructor_options.get("group")
        if not _is_widget(owner):
            return widget
        widget = owner


def _deselect_others(widget):
    """Record that the other RadioButtons in the group of `widget` are not
    selected."""
    owner = _get_radio_group(widget)
    for other in list(widget._session._widget_map.values()):
        if (other is not widget and other._js_class == "RadioButton" and
                other._state.get("state") and
                _get_radio_group(other) is owner):
            other._state["state"] = False


# --- called by the generated methods, and by the session ---

def store_setter_state(widget, state_key, args):
    """Record the state for a call of a ``set_*`` method.

    Parameters
    ----------
    widget : Widget
        The widget whose method is called

    state_key : str
        The key in the state of the widget

    args : tuple
        The arguments of the call
    """
    state = widget._state
    js_class = widget._js_class
    value = args[0] if len(args) == 1 else args

    if js_class in _INDEXED_CONTAINERS and state_key == "index":
        if not (isinstance(value, int) and
                0 <= value < len(widget._children)):
            # the browser ignores it
            return

    elif js_class in _NUMERIC_DEFAULTS and state_key == "limits":
        cur_value = _numeric_get_value(widget)
        step = _get_limits(widget)[2]
        value = tuple(args[:2]) + (_first(*args[2:3], step),)
        state["limits"] = value
        # NOTE: recorded after the limits, as they are replayed in this
        # order when a browser connects
        state.pop("value", None)
        state["value"] = _limit_value(widget, cur_value)

    elif js_class == "Dial" and state_key == "marks":
        cur_value = _numeric_get_value(widget)
        # NOTE: a tuple would be replayed as several arguments
        value = state["marks"] = list(value or [])
        # (as for the limits)
        state.pop("value", None)
        state["value"] = _limit_value(widget, cur_value)

    elif (js_class in _NUMERIC_DEFAULTS and state_key == "value" and
          value is not None):
        value = _limit_value(widget, value)

    state[state_key] = value
    # Mark as user-set so reconstruction knows to replay this key
    # (callback-captured values for the same key don't get marked).
    widget._user_set_state.add(state_key)

    if js_class == "RadioButton" and state_key == "state" and value:
        _deselect_others(widget)


def settle_callback(widget, action):
    """Update the state of the widgets that depend on `widget`, after the
    state reported by its callback `action` has been recorded."""
    if (widget._js_class == "RadioButton" and action == "activated" and
            widget._state.get("state")):
        _deselect_others(widget)


# --- item lists (ComboBox) ---

def settle_items(widget, items):
    """Record the index of the current text, after an item has been
    inserted in or deleted from `items`."""
    text = widget._state.get("text", "")
    if not items:
        # the next item to be added is selected
        widget._state.pop("index", None)
    elif "index" in widget._state and text in items:
        widget._state["index"] = items.index(text)


def delete_item(widget, items, item):
    """Delete an item from `items`, the list of items of `widget`.

    If it is the current one, the one that takes its place becomes the
    current one, unless the user can edit the text.

    Parameters
    ----------
    widget : Widget
        The widget that has the items

    items : list of str
        The items; changed in place

    item : str or int
        The item to delete, or its index
    """
    if not isinstance(item, int):
        if item not in items:
            return
        item = items.index(item)
    if not 0 <= item < len(items):
        return
    state = widget._state
    text = state.get("text", "")
    was_current = (text in items and items.index(text) == item)
    items.pop(item)
    if was_current and not state.get("editable"):
        state["text"] = items[min(item, len(items) - 1)] if items else ""
    settle_items(widget, items)


# --- children with a position ---

def _drop_child(widget, child):
    """Remove `child` from the record of the children of `widget`; it
    becomes a root widget."""
    widget._children = [entry for entry in widget._children
                        if entry[0] is not child]
    child._parent = None
    roots = widget._session._root_widgets
    if child not in roots:
        roots.append(child)


def _adopt_child(widget, child):
    """Record that `widget` is the parent of `child`."""
    old_parent = child._parent
    if old_parent is not None:
        old_parent._children = [entry for entry in old_parent._children
                                if entry[0] is not child]
    child._parent = widget
    roots = widget._session._root_widgets
    if child in roots:
        roots.remove(child)


def _box_insert_widget(self, index, child, stretch=0):
    """insert_widget(index, child, stretch=0): insert `child` at position
    `index` (-1 appends)."""
    if _is_widget(child):
        _adopt_child(self, child)
        # (a Dialog has its buttons as children, too)
        places = [i for i, entry in enumerate(self._children)
                  if entry[2] == "add_widget"]
        pos = len(self._children)
        if 0 <= index < len(places):
            pos = places[index]
        self._children.insert(pos, (child, (stretch,), "add_widget", 0))
        # reconstruction replays the children in sequence order
        seqs = sorted([entry[3] for entry in self._children
                       if entry[0] is not child] + [self._add_seq])
        self._add_seq += 1
        self._children = [entry[:3] + (seq,)
                          for entry, seq in zip(self._children, seqs)]
    return self._call("insert_widget", index, child, stretch)


# --- GridBox ---

def _get_grid_size(widget):
    return (_first(widget._state.get("rows"), 1),
            _first(widget._state.get("columns"), 1))


def _set_grid_size(widget, rows, columns):
    # NOTE: in the options, too, so that the grid is created with this
    # size when a browser connects
    size = dict(rows=rows, columns=columns)
    widget._state.update(size)
    widget._constructor_options.update(size)


_GRID_STRETCH = ("row_stretch", "column_stretch")


def _get_grid_stretch(widget, axis):
    return list(widget._constructor_options.get(_GRID_STRETCH[axis]) or [])


def _set_grid_stretch(widget, axis, stretch):
    # NOTE: only in the options, with which the grid is created when a
    # browser connects
    widget._constructor_options[_GRID_STRETCH[axis]] = stretch


def _grid_change_stretch(widget, axis, index, value):
    """Record the stretch of a row (axis 0) or column (axis 1)."""
    if index < 0 or value < 0:
        raise ValueError("invalid index or stretch: {}, {}".format(
            index, value))
    stretch = _get_grid_stretch(widget, axis)
    stretch += [0] * (index + 1 - len(stretch))
    stretch[index] = value
    _set_grid_stretch(widget, axis, stretch)


def _grid_set_row_stretch(self, row, stretch):
    """set_row_stretch(row, stretch): set the share of the extra height that
    a row gets (0 for none)."""
    _grid_change_stretch(self, 0, row, stretch)
    return self._call("set_row_stretch", row, stretch)


def _grid_set_column_stretch(self, col, stretch):
    """set_column_stretch(col, stretch): set the share of the extra width
    that a column gets (0 for none)."""
    _grid_change_stretch(self, 1, col, stretch)
    return self._call("set_column_stretch", col, stretch)


def _grid_put(widget, child, row, col):
    """Record that `child` is added in a cell, in place of the one there."""
    rows, columns = _get_grid_size(widget)
    _set_grid_size(widget, max(rows, row + 1), max(columns, col + 1))
    if not _is_widget(child):
        return
    for entry in list(widget._children):
        if tuple(entry[1]) == (row, col) and entry[0] is not child:
            _drop_child(widget, entry[0])
    _adopt_child(widget, child)
    widget._children.append((child, (row, col), "add_widget",
                             widget._add_seq))
    widget._add_seq += 1


def _grid_shift(widget, axis, index, amount):
    """Record that the widgets from `index` on have moved.

    Parameters
    ----------
    widget : Widget
        The GridBox

    axis : int
        0 for rows, 1 for columns

    index : int
        The first row or column that has moved

    amount : int
        How far
    """
    children = []
    for child, cell, method, seq in widget._children:
        cell = list(cell)
        if cell[axis] >= index:
            cell[axis] += amount
        children.append((child, tuple(cell), method, seq))
    widget._children = children


def _grid_add_widget(self, child, row, col):
    """add_widget(child, row, col): add `child` in a cell of the grid, in
    place of the widget that is there (if any)."""
    _grid_put(self, child, row, col)
    return self._call("add_widget", child, row, col)


def _grid_insert(widget, axis, index, widgets):
    _grid_shift(widget, axis, index, 1)
    size = list(_get_grid_size(widget))
    stretch = _get_grid_stretch(widget, axis)
    if index < min(size[axis], len(stretch)):
        stretch.insert(index, 0)
        _set_grid_stretch(widget, axis, stretch)
    size[axis] += 1
    _set_grid_size(widget, *size)
    for i, child in enumerate(widgets or []):
        _grid_put(widget, child, *((index, i) if axis == 0 else (i, index)))


def _grid_delete(widget, axis, index):
    size = list(_get_grid_size(widget))
    if not 0 <= index < size[axis]:
        raise ValueError("Index ({}) out of bounds ({})".format(
            index, size[axis]))
    for entry in list(widget._children):
        if entry[1][axis] == index:
            _drop_child(widget, entry[0])
    _grid_shift(widget, axis, index + 1, -1)
    stretch = _get_grid_stretch(widget, axis)
    if index < len(stretch):
        del stretch[index]
        _set_grid_stretch(widget, axis, stretch)
    size[axis] = max(1, size[axis] - 1)
    _set_grid_size(widget, *size)


def _grid_insert_row(self, index, widgets=None):
    """insert_row(index, widgets=None): insert a row, with `widgets` in it
    (if given)."""
    _grid_insert(self, 0, index, widgets)
    return self._call("insert_row", index, _as_list(widgets))


def _grid_insert_column(self, index, widgets=None):
    """insert_column(index, widgets=None): insert a column, with `widgets`
    in it (if given)."""
    _grid_insert(self, 1, index, widgets)
    return self._call("insert_column", index, _as_list(widgets))


def _grid_append_row(self, widgets):
    """append_row(widgets): add a row with `widgets` at the bottom."""
    row = _get_grid_size(self)[0]
    for i, child in enumerate(widgets):
        _grid_put(self, child, row, i)
    return self._call("append_row", _as_list(widgets))


def _grid_append_column(self, widgets):
    """append_column(widgets): add a column with `widgets` at the right."""
    col = _get_grid_size(self)[1]
    for i, child in enumerate(widgets):
        _grid_put(self, child, i, col)
    return self._call("append_column", _as_list(widgets))


def _grid_delete_row(self, index):
    """delete_row(index): delete a row, and remove the widgets in it.
    Raises a ValueError if there is no such row."""
    _grid_delete(self, 0, index)
    return self._call("delete_row", index)


def _grid_delete_column(self, index):
    """delete_column(index): delete a column, and remove the widgets in it.
    Raises a ValueError if there is no such column."""
    _grid_delete(self, 1, index)
    return self._call("delete_column", index)


def _as_list(widgets):
    # (widget references are only converted in lists)
    return None if widgets is None else list(widgets)


STATE_CUSTOM_METHODS = {
    ("SpinBox", "get_value"): _numeric_get_value,
    ("Slider", "get_value"): _numeric_get_value,
    ("Dial", "get_value"): _numeric_get_value,
    ("Box", "insert_widget"): _box_insert_widget,
    ("VBox", "insert_widget"): _box_insert_widget,
    ("HBox", "insert_widget"): _box_insert_widget,
    ("ButtonBox", "insert_widget"): _box_insert_widget,
    ("Dialog", "insert_widget"): _box_insert_widget,
    ("GridBox", "add_widget"): _grid_add_widget,
    ("GridBox", "set_row_stretch"): _grid_set_row_stretch,
    ("GridBox", "set_column_stretch"): _grid_set_column_stretch,
    ("GridBox", "insert_row"): _grid_insert_row,
    ("GridBox", "append_row"): _grid_append_row,
    ("GridBox", "delete_row"): _grid_delete_row,
    ("GridBox", "insert_column"): _grid_insert_column,
    ("GridBox", "append_column"): _grid_append_column,
    ("GridBox", "delete_column"): _grid_delete_column,
}
