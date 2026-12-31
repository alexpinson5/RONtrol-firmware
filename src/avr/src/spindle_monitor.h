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

#pragma once

#include <stdbool.h>
#include <stdint.h>


/// Detects a spindle that is not turning although it was told to.  Has no
/// hardware dependencies so it can be tested on a PC.
typedef struct {
  float target;
  float actual;
  uint32_t since; // Last time the spindle was not suspect
} spindle_monitor_t;


/// Call regularly with the signed commanded power, the power the VFD reports,
/// and the time in ms.  Returns true once @param actual has been under
/// @param min_ratio of @param target, and not changing, for @param timeout ms.
/// A spindle still speeding up, slowing down or reversing keeps changing, so
/// no limit on the VFD's ramp times is needed.
bool spindle_monitor_stopped(spindle_monitor_t &m, float target, float actual,
                             float min_ratio, uint32_t timeout, uint32_t now);
