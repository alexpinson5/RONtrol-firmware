/******************************************************************************\

                  This file is part of the Buildbotics firmware.

         Copyright (c) 2015 - 2023, Buildbotics LLC, All rights reserved.

          This Source describes Open Hardware and is licensed under the
                                  CERN-OHL-S v2.

          You may redistribute and modify this Source and make products
     using it under the terms of the CERN-OHL-S v2 (https:/cern.ch/cern-ohl).
            This Source is distributed WITHOUT ANY EXPRESS OR IMPLIED
     WARRANTY, INCLUDING OF MERCHANTABILITY, SATISFACTORY QUALITY AND FITNESS
      FOR A PARTICULAR PURPOSE. Please see the CERN-OHL-S v2 for applicable
                                   conditions.

                 Source location: https://github.com/buildbotics

       As per CERN-OHL-S v2 section 4, should You produce hardware based on
     these sources, You must maintain the Source Location clearly visible on
     the external case of the CNC Controller or other product you make using
                                   this Source.

                 For more information, email info@buildbotics.com

\******************************************************************************/

#include "spindle_monitor.h"

#include <math.h>


bool spindle_monitor_stopped(spindle_monitor_t &m, float target, float actual,
                             float min_ratio, uint32_t timeout, uint32_t now) {
  // Note, an unknown speed is NaN, which never equals itself, so never trips
  const bool changed = target != m.target || actual != m.actual;
  const bool slow    = fabs(actual) < min_ratio * fabs(target);

  m.target = target;
  m.actual = actual;

  if (changed || !slow) {
    m.since = now;
    return false;
  }

  return timeout <= now - m.since;
}
