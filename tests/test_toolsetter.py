'''Tests for the toolsetter: the M137 (measure), M138 (move) and M139 (spindle nose) GCode that
bbctrl.Toolsetter generates, and how the Planner acts on it at plan time.

The Planner is faked at its seams (controller state, config, offsets and the
command queue).  The tests at the end run the generated GCode through the
real CAMotics planner, when it is importable, to check the contract the
fakes stand in for: the named parameters arrive as set blocks, in order,
around a seek on the probe port.
'''

import os
import re

import pytest

from bbctrl import Cmd
from bbctrl import Toolsetter
from bbctrl.Planner import Planner
from bbctrl.State import State
from bbctrl.Toolsetter import Settings, expand


def settings(**changes):
    values = dict(enabled = True, x = 100, y = -50.5, safe_z = -5,
                  max_travel = 80, seek_velocity = 0.3, latch_velocity = 0.03,
                  latch_backoff = 2, nose_travel = 140)
    values.update(changes)
    return Settings(**values)


def code_lines(gcode):
    'Lines with comments and indentation removed, blank lines dropped.'
    lines = [re.sub(r'\([^)]*\)', '', line).strip()
             for line in gcode.split('\n')]
    return [line for line in lines if line]


BODIES = {'M137': 'MEASURE\n', 'M138': 'MOVE\n', 'M139': 'NOSE\n'}


# --- the generated GCode ----------------------------------------------------

def test_move_rises_to_safe_z_before_moving_over_the_setter():
    lines = code_lines(Toolsetter.move_gcode(settings()))
    z = lines.index('G53 G0 Z-5')
    xy = lines.index('G53 G0 X100 Y-50.5')
    assert z < xy


def test_move_works_in_absolute_millimeters():
    lines = code_lines(Toolsetter.move_gcode(settings()))
    assert lines.index('G21 G90') < lines.index('G53 G0 Z-5')


def test_measure_stops_the_spindle_before_moving():
    lines = code_lines(Toolsetter.measure_gcode(settings()))
    assert lines.index('M5 M9') < lines.index('G53 G0 Z-5')


def test_measure_checks_the_tool_before_any_move():
    lines = code_lines(Toolsetter.measure_gcode(settings()))
    first_move = min(i for i, line in enumerate(lines) if ' G0 ' in
                     ' %s ' % line or 'G38.2' in line)
    assert lines.index('#<_toolsetter_tool> = #5400') < first_move


def test_measure_probes_fast_then_slow_between_the_seek_flags():
    lines = code_lines(Toolsetter.measure_gcode(settings()))
    start = lines.index('#<_toolsetter_seek> = 1')
    end = lines.index('#<_toolsetter_seek> = 0')

    assert lines[start + 1:end] == [
        'G91 G38.2 Z-80 F300',   # seek: max travel at 0.3 m/min
        '#<_toolsetter_touch> = [#5063 + 5]',  # height above safe Z, -5
        'G0 Z2',                 # back off
        'G38.2 Z-4 F30',         # latch: twice the backoff at 0.03 m/min
        'G90']


def test_measure_stores_the_length_from_the_nose_reference_then_applies_it():
    lines = code_lines(Toolsetter.measure_gcode(settings()))
    store = lines.index('G10 L1 P#5400 Z[#5063 - #<_tool_reference_z>]')

    assert lines.index('#<_toolsetter_seek> = 0') < store
    assert lines[store + 1] == 'G43 H#5400'
    assert lines[store + 2] == 'G53 G0 Z-5'   # back up to safe Z


@pytest.mark.parametrize('make', [Toolsetter.move_gcode,
                                  Toolsetter.measure_gcode,
                                  Toolsetter.nose_gcode])
def test_callers_units_and_distance_mode_are_restored(make):
    lines = code_lines(make(settings()))

    assert lines[-6:] == [
        'O9138 if [#<_toolsetter_incremental>]', 'G91', 'O9138 endif',
        'O9137 if [#<_toolsetter_imperial>]', 'G20', 'O9137 endif']
    assert lines.index('#<_toolsetter_imperial> = #<_imperial>') < \
        lines.index('G21 G90')


def test_nose_is_checked_then_probed_and_stored_from_safe_z():
    lines = code_lines(Toolsetter.nose_gcode(settings()))

    assert lines[:-6] == [
        '#<_toolsetter_check> = 139',
        'M5 M9',
        '#<_toolsetter_imperial> = #<_imperial>',
        '#<_toolsetter_incremental> = #<_incremental_distance_mode>',
        'G21 G90',
        'G53 G0 Z-5',
        'G53 G0 X100 Y-50.5',
        '#<_toolsetter_seek> = 1',
        'G91 G38.2 Z-140 F300',  # nose travel, not max travel
        '#<_toolsetter_touch> = [#5063 + 5]',
        'G0 Z2',
        'G38.2 Z-4 F30',
        'G90',
        '#<_toolsetter_seek> = 0',
        '#<_toolsetter_nose> = #5063',
        'G53 G0 Z-5']


def test_numbers_have_no_exponent_or_trailing_zeros():
    lines = code_lines(Toolsetter.move_gcode(
        settings(x = 0.00001, y = 1234.5000, safe_z = -0.0)))
    assert 'G53 G0 X0 Y1234.5' in lines
    assert 'G53 G0 Z0' in lines


def test_settings_are_read_from_the_flat_config_names():
    config = {'toolsetter-enabled': True, 'toolsetter-x': 1,
              'toolsetter-y': 2, 'toolsetter-safe-z': 3,
              'toolsetter-max-travel': 4, 'toolsetter-seek-velocity': 5,
              'toolsetter-latch-velocity': 6, 'toolsetter-latch-backoff': 7,
              'toolsetter-nose-travel': 8}
    assert Settings.from_config(config) == \
        Settings(True, 1, 2, 3, 4, 5, 6, 7, 8)


# --- refusals ---------------------------------------------------------------

def test_disabled_toolsetter_refuses_all_codes():
    overrides = Toolsetter.overrides(settings(enabled = False), 10)

    assert code_lines(overrides['M137']) == ['#<_toolsetter_refused> = 137']
    assert code_lines(overrides['M138']) == ['#<_toolsetter_refused> = 138']
    assert set(Toolsetter.refusals(settings(enabled = False), 10)) == \
        {137, 138, 139}
    assert code_lines(overrides['M139']) == ['#<_toolsetter_refused> = 139']


def test_unset_nose_reference_refuses_measuring_but_not_moving():
    overrides = Toolsetter.overrides(settings(), 0)

    assert code_lines(overrides['M137']) == ['#<_toolsetter_refused> = 137']
    assert overrides['M138'] == Toolsetter.move_gcode(settings())


@pytest.mark.parametrize('name', ['max_travel', 'seek_velocity',
                                  'latch_velocity', 'latch_backoff'])
def test_zero_probing_settings_refuse_measuring(name):
    assert 137 in Toolsetter.refusals(settings(**{name: 0}), 10)


@pytest.mark.parametrize('name', ['nose_travel', 'seek_velocity',
                                  'latch_velocity', 'latch_backoff'])
def test_zero_probing_settings_refuse_measuring_the_nose(name):
    assert 139 in Toolsetter.refusals(settings(**{name: 0}), 10)


def test_the_two_travel_settings_do_not_affect_each_other():
    assert set(Toolsetter.refusals(settings(max_travel = 0), 10)) == {137}
    assert set(Toolsetter.refusals(settings(nose_travel = 0), 10)) == {139}


def test_unset_nose_reference_does_not_refuse_measuring_the_nose():
    assert Toolsetter.overrides(settings(), 0)['M139'] == \
        Toolsetter.nose_gcode(settings())


def test_configured_toolsetter_refuses_nothing():
    assert Toolsetter.refusals(settings(), 10) == {}


# --- writing the bodies into other macros ------------------------------------

def test_expand_leaves_gcode_without_the_codes_alone():
    assert expand('', BODIES) == ''
    assert expand('M0 M6\nG0 X1', BODIES) == 'M0 M6\nG0 X1'


def test_expand_replaces_one_code_and_keeps_the_rest_of_its_line_first():
    assert expand('M6 M137\nG0 X1', BODIES) == 'M6\nMEASURE\nG0 X1'


def test_expand_replaces_a_code_on_a_line_of_its_own():
    assert expand('M138', BODIES) == 'MOVE'


def test_expand_replaces_two_codes_on_one_line_in_order():
    assert expand('M138 M137', BODIES) == 'MOVE\nMEASURE'


def test_expand_replaces_every_occurrence():
    gcode = 'M137\nG0 X0\nm137\nM0137 (leading zero)\nM138'
    assert expand(gcode, BODIES) == \
        'MEASURE\nG0 X0\nMEASURE\n(leading zero)\nMEASURE\nMOVE'


def test_expand_replaces_the_nose_code():
    assert expand('M139', BODIES) == 'NOSE'


def test_expand_ignores_codes_in_comments():
    gcode = '(M137 measures)\nM6 ; then M138'
    assert expand(gcode, BODIES) == gcode


def test_expand_ignores_near_misses():
    gcode = 'M1370\nM137.5\nM13\n#137 = 1\nG137'
    assert expand(gcode, BODIES) == gcode


# --- the probe seek ids on the wire -----------------------------------------

AVR_SEEK_C = os.path.join(os.path.dirname(__file__), '..', 'src', 'avr', 'src',
                          'seek.c')


def test_probe_seek_ids_match_the_avr_decode_table():
    with open(AVR_SEEK_C) as f: source = f.read()
    decode = dict((int(num), name) for num, name in
                  re.findall(r'case\s+(\d+):\s*return\s+(\w+);', source))

    state = State.__new__(State)
    assert decode[state.get_switch_id('probe')] == 'INPUT_SPINDLE_PROBE'
    assert decode[state.get_switch_id('tool-probe')] == 'INPUT_TOOL_PROBE'


def test_tool_probe_seek_fits_in_one_hex_digit():
    assert Cmd.seek(14, True, True) == Cmd.SEEK + 'e' + chr(ord('0') + 3)


# --- the Planner at plan time -----------------------------------------------

class FakeLog:
    def info(self, *args, **kwargs): pass


class FakeQueue:
    def __init__(self): self.queued = []
    def enqueue(self, id, cb, *args): self.queued.append((id, args))


class FakeState:
    def __init__(self): self.vars = {}
    def get(self, name, default = None): return self.vars.get(name, default)
    def set(self, name, value): self.vars[name] = value
    def get_axis_vector(self, code, scale): return {}
    def get_switch_id(self, switch):
        return {'probe': 1, 'tool-probe': 14, 'z-max': 7}[switch]
    def get_square_switch_id(self, switch): return None
    def is_axis_homed(self, axis): return self.get('%s_homed' % axis, 0)


class FakeOffsets:
    def __init__(self):
        self.tool_reference = -120.0
        self.saved = []

    def set_tool_reference(self, mm): self.tool_reference = mm
    def save(self): self.saved.append(self.tool_reference)
    def to_dict(self): return {'tool_reference': {'z': self.tool_reference}}


class FakeCtrl:
    def __init__(self, config):
        self.state = FakeState()
        self.config = config
        self.offsets = FakeOffsets()


def toolsetter_config(**changes):
    config = {'toolsetter-' + name.replace('_', '-'): value
              for name, value in settings(**changes)._asdict().items()}
    config['tool-change'] = '(Runs on M6)\nM0 M6\nM137'
    config['program-end'] = 'M138\nM2'
    return config


def make_planner(**changes):
    planner = Planner.__new__(Planner)
    planner.ctrl = FakeCtrl(toolsetter_config(**changes))
    planner.log = FakeLog()
    planner.cmdq = FakeQueue()
    planner.end_callbacks = []
    planner.seek_tool_probe = False
    planner.toolsetter_probed = False
    planner.planned_homed = {}
    planner.toolsetter_refusals = {}
    return planner


def encode(planner, block):
    block.setdefault('id', 1)
    return planner._Planner__encode(block)


def set_block(name, value): return {'type': 'set', 'name': name,
                                    'value': value}


def seek_block(switch = 'probe'):
    return {'type': 'seek', 'switch': switch, 'active': True, 'error': True}


def test_planner_sends_a_probe_seek_to_the_spindle_probe():
    planner = make_planner()
    assert encode(planner, seek_block()) == Cmd.seek(1, True, True)


def test_planner_sends_a_probe_seek_to_the_tool_probe_inside_the_toolsetter():
    planner = make_planner()

    encode(planner, set_block('_toolsetter_seek', 1))
    assert encode(planner, seek_block()) == Cmd.seek(14, True, True)

    encode(planner, set_block('_toolsetter_seek', 0))
    assert encode(planner, seek_block()) == Cmd.seek(1, True, True)


def test_toolsetter_seek_leaves_axis_switch_seeks_alone():
    planner = make_planner()
    encode(planner, set_block('_toolsetter_seek', 1))

    assert encode(planner, seek_block('z-max')) == Cmd.seek(7, True, True)


def test_ending_the_program_forgets_the_toolsetter_seek():
    planner = make_planner()
    encode(planner, set_block('_toolsetter_seek', 1))

    planner._end_program(end_all = True)

    assert encode(planner, seek_block()) == Cmd.seek(1, True, True)


@pytest.mark.parametrize('tool', [-1, 0, 100])
def test_measuring_without_a_valid_active_tool_stops(tool):
    planner = make_planner()
    with pytest.raises(RuntimeError, match = 'No active tool'):
        encode(planner, set_block('_toolsetter_tool', tool))


@pytest.mark.parametrize('tool', [1, 42, 99])
def test_measuring_with_an_active_tool_continues(tool):
    encode(make_planner(), set_block('_toolsetter_tool', tool))


def ready_planner(**state):
    planner = make_planner()
    planner.ctrl.state.vars.update(
        dict(x_homed = 1, y_homed = 1, z_homed = 1, tw = 0))
    planner.ctrl.state.vars.update(state)
    return planner


CHECKED = pytest.mark.parametrize('code', [137, 139])


def check(planner, code):
    encode(planner, set_block('_toolsetter_check', code))


@CHECKED
def test_check_passes_when_homed_with_the_setter_clear(code):
    check(ready_planner(), code)


@pytest.mark.parametrize('code', [137, 138, 139])
@pytest.mark.parametrize('axis', 'xyz')
def test_check_stops_when_an_axis_is_not_homed(code, axis):
    with pytest.raises(RuntimeError, match = 'M%d: Home' % code):
        check(ready_planner(**{axis + '_homed': 0}), code)


@CHECKED
def test_check_stops_when_the_setter_is_already_triggered(code):
    with pytest.raises(RuntimeError, match = 'M%d.*already trig' % code):
        check(ready_planner(tw = 1), code)


@CHECKED
@pytest.mark.parametrize('value', [None, 2, 255])
def test_check_stops_when_the_input_is_not_mapped(code, value):
    with pytest.raises(RuntimeError, match = 'M%d: No input' % code):
        check(ready_planner(tw = value), code)


@pytest.mark.parametrize('value', [None, 0, 1])
def test_moving_over_the_setter_does_not_need_its_input(value):
    check(ready_planner(tw = value), 138)


@pytest.mark.parametrize('code,make', [(137, Toolsetter.measure_gcode),
                                       (138, Toolsetter.move_gcode),
                                       (139, Toolsetter.nose_gcode)])
def test_check_comes_first(code, make):
    assert code_lines(make(settings()))[0] == '#<_toolsetter_check> = %d' % code


def test_second_measurement_is_planned_while_the_first_is_on_the_setter():
    planner = ready_planner()
    check(planner, 137)
    encode(planner, set_block('_toolsetter_seek', 1))
    encode(planner, set_block('_toolsetter_seek', 0))
    planner.ctrl.state.set('tw', 1)
    check(planner, 137)

    planner._end_program(end_all = True)  # A new program is checked in full
    with pytest.raises(RuntimeError, match = 'already triggered'):
        check(planner, 137)


def home_block(axis, homed): return set_block('_%s_homed' % axis, homed)


def test_homing_planned_earlier_in_the_program_counts():
    planner = ready_planner(z_homed = 0)
    planner.ctrl.state.find_motor = lambda axis: None
    encode(planner, home_block('z', 1))
    check(planner, 137)

    planner._end_program(end_all = True)  # Stopped before it was homed
    with pytest.raises(RuntimeError, match = 'Home'): check(planner, 137)


def test_unhoming_planned_earlier_in_the_program_counts():
    planner = ready_planner()
    planner.ctrl.state.find_motor = lambda axis: None
    encode(planner, home_block('x', 0))
    with pytest.raises(RuntimeError, match = 'Home'): check(planner, 137)


@pytest.mark.parametrize('height', [0, -0.1])
def test_a_touch_at_safe_z_stops(height):
    with pytest.raises(RuntimeError, match = 'already triggered at safe Z'):
        encode(ready_planner(), set_block('_toolsetter_touch', height))


def test_a_touch_below_safe_z_continues():
    encode(ready_planner(), set_block('_toolsetter_touch', -20))


def test_touch_height_is_measured_from_a_positive_safe_z_too():
    lines = code_lines(Toolsetter.measure_gcode(settings(safe_z = 5)))
    assert '#<_toolsetter_touch> = [#5063 - 5]' in lines


def test_measured_nose_is_saved_and_published_as_the_reference():
    planner = ready_planner()
    encode(planner, set_block('_toolsetter_nose', -187.25))

    assert planner.ctrl.offsets.saved == [-187.25]
    assert planner.ctrl.state.get('tool_reference_z') == -187.25
    assert planner.ctrl.state.get('offset_table') == \
        {'tool_reference': {'z': -187.25}}


def test_a_refused_code_stops_with_its_reason():
    planner = make_planner(enabled = False)
    planner.get_config(False, False)

    with pytest.raises(RuntimeError, match = r'^M138: .*not enabled'):
        encode(planner, set_block('_toolsetter_refused', 138))


def test_config_overrides_m137_to_m139():
    planner = make_planner()
    overrides = planner.get_config(False, False)['overrides']

    assert overrides['M137'] == Toolsetter.measure_gcode(settings())
    assert overrides['M138'] == Toolsetter.move_gcode(settings())
    assert overrides['M139'] == Toolsetter.nose_gcode(settings())


def test_config_writes_the_toolsetter_into_tool_change_and_program_end():
    planner = make_planner()
    overrides = planner.get_config(False, False)['overrides']

    assert overrides['M6'] == '(Runs on M6)\nM0 M6\n' + \
        Toolsetter.measure_gcode(settings()).rstrip('\n')
    assert overrides['M2'] == overrides['M30'] == \
        Toolsetter.move_gcode(settings()) + 'M2'


def test_config_overrides_m137_even_when_disabled():
    # Without an override CAMotics would skip M137 and keep a stale length
    planner = make_planner(enabled = False)
    overrides = planner.get_config(False, False)['overrides']

    assert code_lines(overrides['M137']) == ['#<_toolsetter_refused> = 137']
    assert '#<_toolsetter_refused> = 137' in overrides['M6']


# --- the real planner, when available ---------------------------------------

def _camotics():
    try: from bbctrl import camotics
    except ImportError: camotics = pytest.importorskip('camotics')
    return camotics


def _blocks(gcode, overrides, until_seeks = 1):
    '''Plan GCode with the real planner, answering seeks as found, and return
    the blocks it produces.'''
    planner = _camotics().Planner()
    planner.set_resolver(lambda name, units: 0)
    planner.load_string(gcode, {'default-units': 'METRIC',
                                'overrides': overrides})
    blocks = []
    while planner.has_more():
        block = planner.next()
        blocks.append(block)
        if block['type'] == 'seek': planner.synchronize(1)
    return blocks


def _toolsetter_events(blocks):
    'The toolsetter set blocks and seeks, in plan order.'
    events = []
    for b in blocks:
        if b['type'] == 'seek': events.append(('seek', b['switch']))
        if b['type'] == 'set' and b['name'].startswith('_toolsetter_'):
            events.append((b['name'], b['value']))
    return events


def test_camotics_runs_m137_as_an_override_with_flags_around_the_seeks():
    overrides = Toolsetter.overrides(settings(), -120)
    events = _toolsetter_events(_blocks('T3 M6\nM137\n', overrides))

    assert [e for e in events if e[0] in ('_toolsetter_tool',
                                          '_toolsetter_seek', 'seek')] == [
        ('_toolsetter_tool', 3), ('_toolsetter_seek', 1),
        ('seek', 'probe'), ('seek', 'probe'), ('_toolsetter_seek', 0)]


def test_camotics_checks_the_nose_first_and_stores_it_after_the_seeks():
    overrides = Toolsetter.overrides(settings(), 0)
    names = [e[0] for e in _toolsetter_events(_blocks('M139\n', overrides))
             if e[0] not in ('_toolsetter_imperial',
                             '_toolsetter_incremental')]

    assert names == ['_toolsetter_check', '_toolsetter_seek', 'seek',
                     '_toolsetter_touch', 'seek', '_toolsetter_seek', '_toolsetter_nose']


def test_camotics_runs_m137_written_inside_the_tool_change():
    toolsetter = Toolsetter.overrides(settings(), -120)
    overrides = dict(toolsetter)
    overrides['M6'] = expand('M6\nM137', toolsetter)

    blocks = _blocks('T3 M6\n', overrides)

    assert [b['switch'] for b in blocks if b['type'] == 'seek'] == \
        ['probe', 'probe']
