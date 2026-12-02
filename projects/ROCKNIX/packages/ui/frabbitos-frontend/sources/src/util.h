// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <string>
#include <vector>

namespace fb {

std::string trim(const std::string& s);
std::string toLower(const std::string& s);
bool endsWithNoCase(const std::string& s, const std::string& suffix);
bool fileExists(const std::string& path);
bool dirExists(const std::string& path);
std::string readFile(const std::string& path);
bool writeFile(const std::string& path, const std::string& data);
std::vector<std::string> listDir(const std::string& path);
std::string joinPath(const std::string& a, const std::string& b);
std::string baseName(const std::string& path);
std::string stem(const std::string& path);
std::string dirName(const std::string& path);

// Process / session helpers
std::string runCommand(const std::string& cmd);
std::string homeDir();
std::string configDir();   // writable user config
std::string dataDir();     // read-only package data
std::string themeSearchPath(const std::string& themeDir);

}  // namespace fb
