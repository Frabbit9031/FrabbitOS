// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <string>

#include "library.h"

namespace fb {

struct DeviceStatus {
  int batteryPercent = -1;  // -1 when unknown
  bool charging = false;
  bool wifi = false;
  int volume = -1;
};

DeviceStatus queryStatus();
void refreshVolume(DeviceStatus* status);
void volumeStep(int delta);

int launchGame(const SystemInfo& system, const Game& game);

void powerOff();
void rebootDevice();
void restartFrontend();
void exitToEmulationStation();

}  // namespace fb
