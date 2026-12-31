# RONtrol posts for Fusion 360

| File | Use |
|---|---|
| `rontrol.cps` | Milling, 3 axes plus an optional rotary axis |
| `rontrol_jet.cps` | Laser and other jet cutting |

Based on the Buildbotics Fusion 360 posts. See `LICENSE`.

## Installing
In Fusion's Manufacture workspace, open the Post Library, import the `.cps`
file, then select **RONtrol 4-Axis CNC Controller** when posting.

## Tool changes
`rontrol.cps` outputs `T<n> M6` for every tool, including the first one in the
program. On M6 the control runs the **tool-change** GCode from its Settings.
The default is:

    (Runs on M6, tool change)
    M0 M6 (MSG, Change tool)

It pauses and prompts for the tool, then continues when you do. The post adds
no pause of its own, so the prompt comes only from that GCode. If you edit it:

  * Keep an `M6` in it. That is what makes the new tool the active one.
  * Keep `M0` for a prompt, or remove it for an automatic tool changer.
  * With a toolsetter configured, add `M137` on a line after `M0 M6` to
    measure each tool once it is loaded.

The spindle is stopped and Z retracted before every tool change. With Safe
Retracts set to G53 or G28, the machine must be homed.

After the change the post applies the tool's length with `G43 H<n>`, where
`n` is the length offset number in Fusion's tool library. Keep it the same as
the tool number: the control's Offsets table and `M137` store lengths by tool
number.

The **Output M6** property must be on, as it is by default. With it off the
control neither prompts nor runs the tool-change GCode. Tools marked "Manual
tool change" in Fusion are handled like any other.

## Other properties
**Optional stop** outputs `M1` before tool changes after the first.

**Use coolant** outputs coolant commands. It is off by default, so the load
outputs can be used for something else.

**Spindle Delay** waits this many seconds after the spindle is started, for
spindles that are slow to reach speed.

**Spindle Confirmation** pauses with a prompt (M0) after the spindle is
started, so you can check it is running before the program continues.

![Spindle properties](images/spindle_properties.png)

Spindle Delay and Spindle Confirmation were added by Vincent Schmidt.

## Probing
`probing-x`, `probing-y`, `probing-z` and `probing-xy-outer-corner` are
supported.
