################################################################################
#                                                                              #
#                 This file is part of the Buildbotics firmware.               #
#                                                                              #
#        Copyright (c) 2015 - 2023, Buildbotics LLC, All rights reserved.      #
#                                                                              #
#         This Source describes Open Hardware and is licensed under the        #
#                                 CERN-OHL-S v2.                               #
#                                                                              #
#         You may redistribute and modify this Source and make products        #
#    using it under the terms of the CERN-OHL-S v2 (https:/cern.ch/cern-ohl).  #
#           This Source is distributed WITHOUT ANY EXPRESS OR IMPLIED          #
#    WARRANTY, INCLUDING OF MERCHANTABILITY, SATISFACTORY QUALITY AND FITNESS  #
#     FOR A PARTICULAR PURPOSE. Please see the CERN-OHL-S v2 for applicable    #
#                                  conditions.                                 #
#                                                                              #
#                Source location: https://github.com/buildbotics               #
#                                                                              #
#      As per CERN-OHL-S v2 section 4, should You produce hardware based on    #
#    these sources, You must maintain the Source Location clearly visible on   #
#    the external case of the CNC Controller or other product you make using   #
#                                  this Source.                                #
#                                                                              #
#                For more information, email info@buildbotics.com              #
#                                                                              #
################################################################################


'''
Toolsetter GCode.  M137 measures the active tool on the fixed tool setter (a
G37), M138 only moves over it (a G37.1).  M139 measures the bare spindle nose
and stores it as the reference the tool lengths are measured from.

CAMotics has no G37, but M100-M199 are in its code table as user defined
commands, so the planner runs these as overrides, the way M6 runs the
tool-change GCode.  CAMotics does not nest overrides, so expand() writes the
bodies into the other macros that run as overrides (tool change, program
start and end).

The generated GCode talks to the Planner through named parameters, which
reach it as set blocks in plan order, ahead of the moves that follow them:

  #<_toolsetter_refused> = 137 to 139  the code can't run; stop the program
  #<_toolsetter_tool> = #5400          the active tool, checked before moving
  #<_toolsetter_seek> = 1 ... 0        G38.2 between these watches the tool
                                       probe instead of the spindle probe
  #<_toolsetter_check> = 137 to 139    stop unless homed and, except for M138,
                                       the setter is mapped and clear
  #<_toolsetter_touch> = #5063 less    how far above safe Z the fast touch was;
                         safe Z        stop if it never left safe Z
  #<_toolsetter_nose> = #5063          machine Z to store as the reference

The set blocks are read ahead of the motion.  While one M137 is still touching
the setter the next may already be planned, so the first check can't trust a
triggered setter once a program has probed.  The touch is read after a seek,
when plan and machine agree, and catches a setter stuck on at any time.

Tool lengths are measured from the spindle nose, so a measured length is the
machine Z at which the tool trips the setter (#5063) less the machine Z at
which the bare spindle nose does (the tool reference, #<_tool_reference_z>).

M137 and M139 leave the spindle and coolant off and the feed at the latch
velocity.  All restore units and distance mode.  They do not use M70/M72: M72
would restore the spindle direction and restart a spindle that was running.
'''

import re
from typing import NamedTuple

__all__ = ['Settings', 'MEASURE_CODE', 'MOVE_CODE', 'NOSE_CODE', 'REFUSED',
           'TOOL_CHECK', 'SEEK_FLAG', 'CHECK', 'TOUCH', 'NOSE_RESULT',
           'MIN_TOUCH_DROP', 'overrides', 'refusals', 'expand']


MEASURE_CODE = 'M137'
MOVE_CODE    = 'M138'
NOSE_CODE    = 'M139'

# Named parameters the Planner acts on
REFUSED     = '_toolsetter_refused'
TOOL_CHECK  = '_toolsetter_tool'
SEEK_FLAG   = '_toolsetter_seek'
CHECK       = '_toolsetter_check'
TOUCH       = '_toolsetter_touch'
NOSE_RESULT = '_toolsetter_nose'

# A touch closer below safe Z than this, in mm, means the setter was already on
MIN_TOUCH_DROP = 0.5

# Saved caller modes, restored at the end
_SAVED_IMPERIAL    = '_toolsetter_imperial'
_SAVED_INCREMENTAL = '_toolsetter_incremental'

# O-word labels for the restore conditionals, high to stay clear of programs
_O_UNITS       = 'O9137'
_O_INCREMENTAL = 'O9138'


class Settings(NamedTuple):
    'Toolsetter settings, lengths in mm and velocities in m/min.'
    enabled:        bool
    x:              float
    y:              float
    safe_z:         float
    max_travel:     float
    seek_velocity:  float
    latch_velocity: float
    latch_backoff:  float
    nose_travel:    float


    @classmethod
    def from_config(cls, config) -> 'Settings':
        def get(name): return config.get('toolsetter-' + name)

        return cls(bool(get('enabled')), get('x'), get('y'), get('safe-z'),
                   get('max-travel'), get('seek-velocity'),
                   get('latch-velocity'), get('latch-backoff'),
                   get('nose-travel'))


def _num(value: float) -> str:
    'A GCode number: fixed point, no exponent, no trailing zeros.'
    text = ('%.4f' % value).rstrip('0').rstrip('.')
    return '0' if text in ('', '-0') else text


def _feed(m_per_min: float) -> str: return _num(m_per_min * 1000)


def refusals(settings: Settings, tool_reference: float) -> dict:
    '''Why each code can't run with these settings, as {code number: reason},
    or an empty dict when all can.'''
    if not settings.enabled:
        reason = 'The toolsetter is not enabled.  Configure it on the ' \
            'Probing page.'
        return {137: reason, 138: reason, 139: reason}

    reasons = {}

    if tool_reference == 0:
        reasons[137] = 'The spindle nose reference is not set, so a tool ' \
            'length cannot be measured.'

    for name, codes in (('max_travel',     [137]),
                        ('nose_travel',    [139]),
                        ('seek_velocity',  [137, 139]),
                        ('latch_velocity', [137, 139]),
                        ('latch_backoff',  [137, 139])):
        if not 0 < getattr(settings, name):
            for code in codes:
                reasons[code] = 'Toolsetter %s must be greater than zero.' % \
                    name.replace('_', ' ')

    return reasons


def _refused_gcode(number: int) -> str:
    return '#<%s> = %d\n' % (REFUSED, number)


def _save_lines() -> list:
    'Note the caller\'s units and distance mode, then work in mm absolute.'
    return ['#<%s> = #<_imperial>' % _SAVED_IMPERIAL,
            '#<%s> = #<_incremental_distance_mode>' % _SAVED_INCREMENTAL,
            'G21 G90']


def _restore_lines() -> list:
    return ['%s if [#<%s>]' % (_O_INCREMENTAL, _SAVED_INCREMENTAL),
            '  G91',
            '%s endif' % _O_INCREMENTAL,
            '%s if [#<%s>]' % (_O_UNITS, _SAVED_IMPERIAL),
            '  G20',
            '%s endif' % _O_UNITS]


def _move_lines(s: Settings) -> list:
    'Up to safe Z first, then over the setter: never move sideways low.'
    return ['G53 G0 Z%s' % _num(s.safe_z),
            'G53 G0 X%s Y%s' % (_num(s.x), _num(s.y))]


def move_gcode(s: Settings) -> str:
    lines = ['(%s: move to the toolsetter)' % MOVE_CODE,
             '#<%s> = 138' % CHECK] + _save_lines() + _move_lines(s) + \
             _restore_lines()

    return '\n'.join(lines) + '\n'


def _probe_lines(s: Settings, travel: float) -> list:
    'Touch the setter fast, back off and touch it slowly.  Leaves Z in #5063.'
    sign = '+' if s.safe_z < 0 else '-'

    return ['#<%s> = 1' % SEEK_FLAG,
            'G91 G38.2 Z-%s F%s' % (_num(travel), _feed(s.seek_velocity)),
            '#<%s> = [#5063 %s %s]' % (TOUCH, sign, _num(abs(s.safe_z))),
            'G0 Z%s' % _num(s.latch_backoff),
            'G38.2 Z-%s F%s' % (_num(2 * s.latch_backoff),
                                _feed(s.latch_velocity)),
            'G90',
            '#<%s> = 0' % SEEK_FLAG]


def measure_gcode(s: Settings) -> str:
    lines = [
        '(%s: measure the active tool on the toolsetter)' % MEASURE_CODE,
        '#<%s> = 137' % CHECK,
        '#<%s> = #5400' % TOOL_CHECK,
        'M5 M9',
    ] + _save_lines() + _move_lines(s) + _probe_lines(
        s, s.max_travel) + [
        'G10 L1 P#5400 Z[#5063 - #<_tool_reference_z>]',
        'G43 H#5400',
        'G53 G0 Z%s' % _num(s.safe_z),
    ] + _restore_lines()

    return '\n'.join(lines) + '\n'


def nose_gcode(s: Settings) -> str:
    lines = [
        '(%s: measure the bare spindle nose on the toolsetter)' % NOSE_CODE,
        '#<%s> = 139' % CHECK,
        'M5 M9',
    ] + _save_lines() + _move_lines(s) + _probe_lines(s, s.nose_travel) + [
        '#<%s> = #5063' % NOSE_RESULT,
        'G53 G0 Z%s' % _num(s.safe_z),
    ] + _restore_lines()

    return '\n'.join(lines) + '\n'


def overrides(settings: Settings, tool_reference: float) -> dict:
    'The planner overrides for M137, M138 and M139.'
    reasons = refusals(settings, tool_reference)

    if 137 in reasons: measure = _refused_gcode(137)
    else: measure = measure_gcode(settings)

    if 138 in reasons: move = _refused_gcode(138)
    else: move = move_gcode(settings)

    if 139 in reasons: nose = _refused_gcode(139)
    else: nose = nose_gcode(settings)

    return {MEASURE_CODE: measure, MOVE_CODE: move, NOSE_CODE: nose}


# An M137, M138 or M139 word.  Not M1370 or M137.5, and not part of another word.
_reCode = re.compile(r'(?<![A-Za-z0-9.#])M0*(137|138|139)(?![0-9.])', re.I)

# Parenthesised comments and ; to end of line
_reComment = re.compile(r'\([^)]*\)|;.*$')


def _mask_comments(line: str) -> str:
    return _reComment.sub(lambda m: ' ' * len(m.group()), line)


def expand(gcode: str, bodies: dict) -> str:
    '''Write the M137, M138 and M139 bodies in place of those codes in other GCode.

    A line holding the code keeps its other words, which run first; the body
    follows on its own lines.  Codes inside comments are left alone.'''
    out = []

    for line in gcode.split('\n'):
        found = list(_reCode.finditer(_mask_comments(line)))
        if not found:
            out.append(line)
            continue

        rest = line
        for m in reversed(found):
            rest = rest[:m.start()] + rest[m.end():]

        if rest.strip(): out.append(rest.strip())
        for m in found:
            out.append(bodies['M' + m.group(1)].rstrip('\n'))

    return '\n'.join(out)
