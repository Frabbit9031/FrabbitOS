// SPDX-License-Identifier: GPL-3.0-or-later
#include "launcher.h"

#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#include <cstdlib>

#include "util.h"

namespace fb {
namespace {

}  // namespace

DeviceStatus queryStatus() {
  DeviceStatus status;

  for (const std::string& name : listDir("/sys/class/power_supply")) {
    std::string base = joinPath("/sys/class/power_supply", name);
    std::string uevent = readFile(joinPath(base, "uevent"));
    if (uevent.empty()) continue;

    int capacity = -1;
    std::string state;
    size_t pos = 0;
    while (pos < uevent.size()) {
      size_t lineEnd = uevent.find('\n', pos);
      if (lineEnd == std::string::npos) lineEnd = uevent.size();
      std::string line = uevent.substr(pos, lineEnd - pos);
      pos = lineEnd + 1;
      size_t eq = line.find('=');
      if (eq == std::string::npos) continue;
      std::string key = line.substr(0, eq);
      std::string value = trim(line.substr(eq + 1));
      if (key == "POWER_SUPPLY_CAPACITY") capacity = atoi(value.c_str());
      else if (key == "POWER_SUPPLY_STATUS") state = value;
      else if (key == "POWER_SUPPLY_TYPE" && value != "Battery") capacity = -1;
    }
    if (capacity >= 0) {
      status.batteryPercent = capacity;
      status.charging = (state == "Charging" || state == "Full");
      break;
    }
  }

  std::string oper = trim(readFile("/sys/class/net/wlan0/operstate"));
  status.wifi = (oper == "up");

  return status;
}

void refreshVolume(DeviceStatus* status) {
  if (!status) return;
  std::string v = runCommand("bash -c '. /etc/profile; get_setting system.volume'");
  status->volume = v.empty() ? -1 : atoi(v.c_str());
}

void volumeStep(int delta) {
  const char* action = delta > 0 ? "up" : "down";
  std::string cmd = std::string("bash -c '. /etc/profile; volume ") + action + "'";
  if (system(cmd.c_str()) != 0) {
    // best effort only
  }
}

int launchGame(const SystemInfo& system, const Game& game) {
  if (!system.hasEmulator) return -1;

  pid_t pid = fork();
  if (pid < 0) return -1;
  if (pid == 0) {
    setsid();
    std::string platform = "-P" + system.name;
    std::string core = "--core=" + system.core;
    std::string emu = "--emulator=" + system.emulator;
    execl("/usr/bin/runemu.sh", "runemu.sh", game.path.c_str(), platform.c_str(), core.c_str(),
          emu.c_str(), static_cast<char*>(nullptr));
    _exit(127);
  }

  int statusCode = 0;
  while (waitpid(pid, &statusCode, 0) < 0) {
  }
  return statusCode;
}

void powerOff() {
  if (system("systemctl poweroff") != 0) {
  }
}

void rebootDevice() {
  if (system("systemctl reboot") != 0) {
  }
}

void restartFrontend() {
  char exe[512];
  ssize_t n = readlink("/proc/self/exe", exe, sizeof(exe) - 1);
  if (n <= 0) {
    exe[0] = '\0';
  } else {
    exe[n] = '\0';
  }
  execl(exe, "frabbitos-frontend", static_cast<char*>(nullptr));
  _exit(0);
}

void exitToEmulationStation() {
  execl("/usr/bin/emulationstation", "emulationstation", "--log-path", "/var/log",
        static_cast<char*>(nullptr));
  _exit(0);
}

}  // namespace fb
