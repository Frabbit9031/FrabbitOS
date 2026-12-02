#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2024 ROCKNIX (https://github.com/ROCKNIX)

### setup is the same
. $(dirname $0)/es_settings

### FrabbitOS native frontend takes over when installed; EmulationStation
### stays available as a fallback (and via the "switch to EmulationStation"
### entry inside the frontend settings).
if [ -x /usr/bin/frabbitos-frontend ]; then
  exec /usr/bin/frabbitos-frontend
fi

emulationstation --log-path /var/log
