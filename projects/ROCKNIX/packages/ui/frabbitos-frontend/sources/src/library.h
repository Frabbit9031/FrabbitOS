// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <string>
#include <vector>

namespace fb {

struct Game {
  std::string path;
  std::string name;
  std::string image;
  std::string desc;
};

struct SystemInfo {
  std::string name;
  std::string fullname;
  std::string manufacturer;
  std::string release;
  std::string hardware;
  std::string path;
  std::string platform;
  std::vector<std::string> extensions;
  std::string emulator;
  std::string core;
  bool hasEmulator = false;
  std::vector<Game> games;
  bool scanned = false;
};

class Library {
 public:
  bool load();
  std::vector<SystemInfo>& systems() { return systems_; }
  void scan(SystemInfo& system);
  int gameCount() const;

 private:
  std::vector<SystemInfo> systems_;
};

}  // namespace fb
