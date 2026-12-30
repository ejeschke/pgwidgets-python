"""
Tests for the state that depends on more than the last call: limits, groups
of radio buttons, items, and children with a position.
"""

import asyncio
import inspect

import pytest

from pgwidgets.async_ import widget as async_widget
from pgwidgets.defs import WIDGETS
from pgwidgets.mdi_model import store_geometry
from pgwidgets.state_model import settle_callback
from pgwidgets.sync import widget as sync_widget


class MockSession:
    """Records the calls to the browser."""

    def __init__(self):
        self._sent = []
        self._widget_map = {}
        self._root_widgets = []

    def _call(self, wid, method, *args):
        self._sent.append((method, args))

    def _resolve_arg(self, val):
        return val

    def _resolve_return(self, val):
        return val


class AsyncMockSession(MockSession):
    async def _call(self, wid, method, *args):
        super()._call(wid, method, *args)


class Maker:
    """Makes sync or async widgets, and calls their methods."""

    def __init__(self, module, session):
        self.module = module
        self.session = session

    def make(self, js_class, **options):
        cls = self.module.build_widget_class(js_class, WIDGETS[js_class])
        wid = len(self.session._widget_map) + 1
        w = cls._from_existing(self.session, wid, js_class)
        w._constructor_options = options
        w._state.update(options)
        self.session._widget_map[wid] = w
        self.session._root_widgets.append(w)
        return w

    def call(self, w, method, *args, **kwargs):
        res = getattr(w, method)(*args, **kwargs)
        if inspect.isawaitable(res):
            async def wait():
                return await res
            res = asyncio.run(wait())
        return res


@pytest.fixture(params=['sync', 'async'])
def mk(request):
    if request.param == 'sync':
        return Maker(sync_widget, MockSession())
    return Maker(async_widget, AsyncMockSession())


@pytest.mark.parametrize('js_class, value', [('SpinBox', 0), ('Slider', 50),
                                             ('Dial', 50)])
def test_value_before_the_first_change(mk, js_class, value):
    assert mk.make(js_class).get_value() == value
    assert mk.make(js_class, min=60, max=90).get_value() == 60


@pytest.mark.parametrize('js_class', ['SpinBox', 'Slider', 'Dial'])
def test_value_stays_within_limits(mk, js_class):
    w = mk.make(js_class, value=20)
    mk.call(w, 'set_value', 500)
    assert w.get_value() == (99 if js_class == 'SpinBox' else 100)
    mk.call(w, 'set_limits', 0, 10, 1)
    assert w.get_value() == 10
    # the value doesn't come back
    mk.call(w, 'set_limits', 0, 1000, 1)
    assert w.get_value() == 10
    mk.call(w, 'set_value', 700)
    assert w.get_value() == 700
    # replayed in this order
    assert list(w._state).index('limits') < list(w._state).index('value')


def test_step_is_kept(mk):
    w = mk.make('Slider')
    mk.call(w, 'set_limits', 0, 10, 5)
    mk.call(w, 'set_limits', 0, 20)
    assert w._state['limits'] == (0, 20, 5)
    mk.call(w, 'set_value', 12)
    assert w.get_value() == 10


def test_float_values(mk):
    w = mk.make('SpinBox', dtype='float', max=10.0, step=0.1)
    mk.call(w, 'set_value', 7.3999999999999995)
    assert w.get_value() == 7.4
    w = mk.make('SpinBox')
    mk.call(w, 'set_value', 2.5)
    assert w.get_value() == 3


def test_radio_group(mk):
    a = mk.make('RadioButton')
    b = mk.make('RadioButton', group=a)
    c = mk.make('RadioButton', group=b)
    other = mk.make('RadioButton')
    mk.call(other, 'set_state', True)
    for sel in (a, b, c, a):
        mk.call(sel, 'set_state', True)
        assert [w.get_state() for w in (a, b, c)] == [
            w is sel for w in (a, b, c)]
    # selected by the user
    c._state['state'] = True
    settle_callback(c, 'activated')
    assert [w.get_state() for w in (a, b, c)] == [False, False, True]
    assert other.get_state()


def _combo(mk, **options):
    w = mk.make('ComboBox', **options)
    for text in ('a', 'b', 'c'):
        mk.call(w, 'append_text', text)
    return w


def test_combobox_delete(mk):
    w = _combo(mk)
    mk.call(w, 'set_index', 1)
    mk.call(w, 'delete_alpha', 'b')
    assert (w.get_text(), w.get_index()) == ('c', 1)
    mk.call(w, 'delete_alpha', 'a')
    assert (w.get_text(), w._state['index']) == ('c', 0)
    mk.call(w, 'delete_alpha', 'c')
    assert (w.get_text(), w.get_index()) == ('', -1)
    mk.call(w, 'append_text', 'z')
    assert (w.get_text(), w.get_index()) == ('z', 0)


def test_combobox_insert_keeps_the_selection(mk):
    w = _combo(mk)
    mk.call(w, 'set_index', 1)
    mk.call(w, 'insert_alpha', 'aa')
    assert (w.get_text(), w._state['index']) == ('b', 2)


def test_editable_combobox_keeps_the_text(mk):
    w = _combo(mk, editable=True)
    mk.call(w, 'set_index', 1)
    mk.call(w, 'delete_alpha', 'b')
    assert (w.get_text(), w.get_index()) == ('b', -1)


def _cells(grid):
    return {entry[1]: entry[0] for entry in grid._children}


def test_grid(mk):
    grid = mk.make('GridBox', rows=2, columns=2)
    a, b, c, d, e = [mk.make('Label') for _ in range(5)]
    mk.call(grid, 'add_widget', a, 0, 0)
    mk.call(grid, 'add_widget', b, 1, 1)
    # takes the place of `a`
    mk.call(grid, 'add_widget', c, 0, 0)
    assert _cells(grid) == {(0, 0): c, (1, 1): b}
    assert a._parent is None and a in mk.session._root_widgets
    assert c not in mk.session._root_widgets

    mk.call(grid, 'insert_row', 1, [d, e])
    assert _cells(grid) == {(0, 0): c, (1, 0): d, (1, 1): e, (2, 1): b}
    mk.call(grid, 'insert_column', 0)
    assert _cells(grid) == {(0, 1): c, (1, 1): d, (1, 2): e, (2, 2): b}
    assert (grid._constructor_options['rows'],
            grid._constructor_options['columns']) == (3, 3)
    mk.call(grid, 'delete_row', 1)
    assert _cells(grid) == {(0, 1): c, (1, 2): b}
    assert d in mk.session._root_widgets
    mk.call(grid, 'append_row', [d])
    assert _cells(grid)[(2, 0)] is d
    mk.call(grid, 'append_column', [e])
    assert _cells(grid)[(0, 3)] is e
    mk.call(grid, 'delete_column', 3)
    assert e._parent is None


def test_grid_stretch(mk):
    grid = mk.make('GridBox', rows=2, columns=2)
    options = grid._constructor_options
    mk.call(grid, 'set_row_stretch', 1, 1)
    # a row that doesn't exist yet
    mk.call(grid, 'set_row_stretch', 2, 2)
    mk.call(grid, 'set_column_stretch', 0, 3)
    assert options['row_stretch'] == [0, 1, 2]
    assert options['column_stretch'] == [3]
    mk.call(grid, 'append_row', [])
    assert options['row_stretch'] == [0, 1, 2]
    # it moves with the row
    mk.call(grid, 'insert_row', 1)
    assert options['row_stretch'] == [0, 0, 1, 2]
    mk.call(grid, 'delete_row', 2)
    assert options['row_stretch'] == [0, 0, 2]
    mk.call(grid, 'insert_column', 0)
    assert options['column_stretch'] == [0, 3]
    for args in ((-1, 1), (0, -1)):
        with pytest.raises(ValueError):
            mk.call(grid, 'set_row_stretch', *args)


def test_grid_delete_out_of_range(mk):
    grid = mk.make('GridBox', rows=2, columns=2)
    for method in ('delete_row', 'delete_column'):
        for index in (-1, 2):
            with pytest.raises(ValueError):
                mk.call(grid, method, index)
    assert mk.session._sent == []
    assert (grid._state['rows'], grid._state['columns']) == (2, 2)


def test_box_insert_widget(mk):
    box = mk.make('HBox')
    a, b, c, d = [mk.make('Label') for _ in range(4)]
    mk.call(box, 'add_widget', a, 1)
    mk.call(box, 'insert_widget', 0, b)
    mk.call(box, 'insert_widget', -1, c, stretch=2)
    mk.call(box, 'insert_widget', 1, d)
    assert [entry[0] for entry in box._children] == [b, d, a, c]
    assert {entry[2] for entry in box._children} == {'add_widget'}
    assert box._children[3][1] == (2,)
    seqs = [entry[3] for entry in box._children]
    assert seqs == sorted(set(seqs))


@pytest.mark.parametrize('js_class', ['TabWidget', 'StackWidget'])
def test_index_that_does_not_exist(mk, js_class):
    w = mk.make(js_class)
    for _ in range(2):
        mk.call(w, 'add_widget', mk.make('Label'), {})
    mk.call(w, 'set_index', 1)
    for index in (2, -1):
        mk.call(w, 'set_index', index)
        assert w.get_index() == 1


@pytest.mark.parametrize('js_class', ['TopLevel', 'Dialog'])
def test_window_state(mk, js_class):
    w = mk.make(js_class)
    if not hasattr(w, 'set_window_state'):
        pytest.skip("needs a newer pgwidgets-js")
    assert w.get_window_state() == 'normal'
    mk.call(w, 'set_window_state', 'maximized')
    assert w.get_window_state() == 'maximized'


def test_mdi_children(mk):
    """What is done to a sub-window is replayed to the next browser."""
    mdi, one, two = [mk.make(name) for name in ('MDIWidget', 'Label', 'Label')]
    if not hasattr(mdi, 'set_child_state'):
        pytest.skip("needs a newer pgwidgets-js")
    mk.call(mdi, 'add_widget', one, dict(title='One'))
    mk.call(mdi, 'add_widget', two, dict(title='Two'))

    def options():
        assert [entry[0] for entry in mdi._children] == [one, two]
        assert mdi._children[1][1] == (dict(title='Two'),)
        return mdi._children[0][1][0]

    assert mdi.get_child_state(one) == 'normal'
    mk.call(mdi, 'move_child', one, 10, 20)
    mk.call(mdi, 'resize_child', one, 200, 100)
    mk.call(mdi, 'set_child_state', one, 'maximized')
    assert mdi.get_child_state(one) == 'maximized'
    # what the browser reports now isn't the geometry to go back to
    store_geometry(mdi, one, 'size', (800, 600))
    assert options() == dict(title='One', x=10, y=20, width=200, height=100,
                             state='maximized')
    # moving restores a maximized window, but not a minimized one
    mk.call(mdi, 'move_child', one, 30, 40)
    assert mdi.get_child_state(one) == 'normal'
    mk.call(mdi, 'set_child_state', one, 'minimized')
    mk.call(mdi, 'move_child', one, 50, 60)
    assert mdi.get_child_state(one) == 'minimized'
    assert (options()['x'], options()['y']) == (30, 40)
    mk.call(mdi, 'cascade_windows')
    assert mdi.get_child_state(one) == 'normal'
    store_geometry(mdi, one, 'size', (300, 200))
    store_geometry(mdi, one, 'position', (5, 6))
    assert options() == dict(title='One', x=5, y=6, width=300, height=200,
                             state='normal')
    with pytest.raises(ValueError):
        mdi.set_child_state(one, 'huge')
    mk.call(mdi, 'lower_child', one)
    assert mk.session._sent[-1] == ('lower_child', (one,))


def test_dial_marks(mk):
    if 'marks' not in WIDGETS['Dial']['options']:
        pytest.skip("needs a newer pgwidgets-js")
    w = mk.make('Dial', marks_only=True, value=0)
    mk.call(w, 'set_limits', 0, 10, 1)
    mk.call(w, 'set_marks', ((1, 'U'), (2, 'B'), 6))
    assert w.get_value() == 1
    mk.call(w, 'set_value', 5)
    assert w.get_value() == 6
    # replayed in this order, and the marks as one argument
    assert list(w._state)[-3:] == ['limits', 'marks', 'value']
    assert w._state['marks'] == [(1, 'U'), (2, 'B'), 6]
    # one that isn't within the limits
    mk.call(w, 'set_limits', 0, 5, 1)
    assert w.get_value() == 2
    mk.call(w, 'set_marks', None)
    mk.call(w, 'set_value', 4)
    assert w.get_value() == 4
