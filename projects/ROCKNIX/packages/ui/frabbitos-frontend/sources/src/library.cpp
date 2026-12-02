// SPDX-License-Identifier: GPL-3.0-or-later
#include "library.h"

#include <algorithm>
#include <cstdlib>
#include <cstring>
#include <dirent.h>
#include <sys/stat.h>
#include <unordered_map>

#include "util.h"

namespace fb {
namespace {

std::string decodeEntities(const std::string& in) {
  std::string out;
  out.reserve(in.size());
  for (size_t i = 0; i < in.size(); ++i) {
    if (in[i] != '&') {
      out.push_back(in[i]);
      continue;
    }
    size_t semi = in.find(';', i + 1);
    if (semi == std::string::npos || semi - i > 10) {
      out.push_back(in[i]);
      continue;
    }
    std::string ent = in.substr(i + 1, semi - i - 1);
    if (ent == "amp") out.push_back('&');
    else if (ent == "lt") out.push_back('<');
    else if (ent == "gt") out.push_back('>');
    else if (ent == "quot") out.push_back('"');
    else if (ent == "apos") out.push_back('\'');
    else if (!ent.empty() && ent[0] == '#') {
      int code = ent.size() > 1 && (ent[1] == 'x' || ent[1] == 'X')
                     ? static_cast<int>(strtol(ent.c_str() + 2, nullptr, 16))
                     : atoi(ent.c_str() + 1);
      if (code > 0 && code < 128) {
        out.push_back(static_cast<char>(code));
      } else {
        out += in.substr(i, semi - i + 1);
      }
    } else {
      out += in.substr(i, semi - i + 1);
    }
    i = semi;
  }
  return out;
}

// Returns the text content of the first <tag ...>...</tag> inside [from, to).
std::string tagText(const std::string& xml, const std::string& tag, size_t from = 0,
                    size_t to = std::string::npos, size_t* endPos = nullptr) {
  if (to == std::string::npos || to > xml.size()) to = xml.size();
  std::string openNeedle = "<" + tag;
  size_t open = xml.find(openNeedle, from);
  while (open != std::string::npos && open < to) {
    char next = open + openNeedle.size() < xml.size() ? xml[open + openNeedle.size()] : '\0';
    if (next == '>' || next == ' ' || next == '\t' || next == '\n' || next == '\r' || next == '/') {
      break;
    }
    open = xml.find(openNeedle, open + 1);
  }
  if (open == std::string::npos || open >= to) return std::string();

  size_t openEnd = xml.find('>', open);
  if (openEnd == std::string::npos || openEnd >= to) return std::string();
  if (xml[openEnd - 1] == '/') {
    if (endPos) *endPos = openEnd + 1;
    return std::string();
  }
  std::string closeNeedle = "</" + tag + ">";
  size_t close = xml.find(closeNeedle, openEnd + 1);
  if (close == std::string::npos || close >= to) return std::string();
  if (endPos) *endPos = close + closeNeedle.size();
  return trim(decodeEntities(xml.substr(openEnd + 1, close - openEnd - 1)));
}

std::string attrValue(const std::string& tagBody, const std::string& attr) {
  std::string needle = attr + "=\"";
  size_t p = tagBody.find(needle);
  if (p == std::string::npos) return std::string();
  size_t start = p + needle.size();
  size_t end = tagBody.find('"', start);
  if (end == std::string::npos) return std::string();
  return tagBody.substr(start, end - start);
}

std::string normalizeRomPath(const std::string& raw, const std::string& baseDir) {
  std::string p = trim(raw);
  if (p.empty()) return p;
  if (p.rfind("./", 0) == 0) return joinPath(baseDir, p.substr(2));
  if (p[0] == '/') return p;
  return joinPath(baseDir, p);
}

std::string resolveCover(const std::string& systemDir, const std::string& romPath) {
  std::string name = stem(romPath);
  static const char* kSuffixes[] = {"-image.png", "-image.jpg", ".png", ".jpg"};
  for (const char* suffix : kSuffixes) {
    std::string candidate = joinPath(systemDir, "images/" + name + suffix);
    if (fileExists(candidate)) return candidate;
  }
  for (const char* suffix : kSuffixes) {
    std::string candidate = joinPath(systemDir, "media/images/" + name + suffix);
    if (fileExists(candidate)) return candidate;
  }
  return std::string();
}

bool hasExtension(const std::string& fileName, const std::vector<std::string>& exts) {
  for (const auto& ext : exts) {
    if (endsWithNoCase(fileName, ext)) return true;
  }
  return false;
}

void walkRoms(const std::string& dir, const std::vector<std::string>& exts, int depth,
              std::vector<std::string>* out) {
  if (depth > 4) return;
  for (const std::string& entry : listDir(dir)) {
    if (entry.empty() || entry[0] == '.') continue;
    std::string full = joinPath(dir, entry);
    struct stat st;
    if (stat(full.c_str(), &st) != 0) continue;
    if (S_ISDIR(st.st_mode)) {
      walkRoms(full, exts, depth + 1, out);
    } else if (S_ISREG(st.st_mode) && hasExtension(entry, exts)) {
      out->push_back(full);
    }
  }
}

bool readGamelist(const std::string& systemDir, std::unordered_map<std::string, Game>* out) {
  std::string path = joinPath(systemDir, "gamelist.xml");
  if (!fileExists(path)) return false;
  std::string xml = readFile(path);
  if (xml.empty()) return false;

  size_t pos = 0;
  while ((pos = xml.find("<game", pos)) != std::string::npos) {
    size_t openEnd = xml.find('>', pos);
    if (openEnd == std::string::npos) break;
    size_t close = xml.find("</game>", openEnd);
    if (close == std::string::npos) break;

    std::string block = xml.substr(openEnd + 1, close - openEnd - 1);
    std::string rel = tagText(block, "path");
    if (!rel.empty()) {
      Game g;
      g.path = normalizeRomPath(rel, systemDir);
      g.name = tagText(block, "name");
      std::string img = tagText(block, "image");
      if (!img.empty()) g.image = normalizeRomPath(img, systemDir);
      g.desc = tagText(block, "desc");
      if (g.name.empty()) g.name = stem(g.path);
      (*out)[g.path] = g;
    }
    pos = close + 7;
  }
  return true;
}

}  // namespace

bool Library::load() {
  systems_.clear();
  std::string cfg;
  const char* candidates[] = {
      "/storage/.config/emulationstation/es_systems.cfg",
      "/etc/emulationstation/es_systems.cfg",
      "/usr/config/emulationstation/es_systems.cfg",
  };
  for (const char* c : candidates) {
    if (fileExists(c)) {
      cfg = c;
      break;
    }
  }
  if (cfg.empty()) return false;

  std::string xml = readFile(cfg);
  size_t pos = 0;
  while ((pos = xml.find("<system>", pos)) != std::string::npos) {
    size_t end = xml.find("</system>", pos);
    if (end == std::string::npos) end = xml.size();
    std::string block = xml.substr(pos, end - pos);
    pos = end + 9;

    SystemInfo sys;
    sys.name = tagText(block, "name");
    if (sys.name.empty()) continue;
    sys.fullname = tagText(block, "fullname");
    if (sys.fullname.empty()) sys.fullname = sys.name;
    sys.manufacturer = tagText(block, "manufacturer");
    sys.release = tagText(block, "release");
    sys.hardware = tagText(block, "hardware");
    sys.path = tagText(block, "path");
    sys.platform = tagText(block, "platform");

    std::string exts = tagText(block, "extension");
    size_t start = 0;
    while (start < exts.size()) {
      size_t sp = exts.find_first_of(" \t", start);
      if (sp == std::string::npos) sp = exts.size();
      std::string ext = trim(exts.substr(start, sp - start));
      if (!ext.empty()) sys.extensions.push_back(ext);
      start = sp + 1;
    }

    // emulator / core selection
    size_t emuEnd = 0;
    std::string emuBlock;
    size_t emuPos = block.find("<emulator");
    if (emuPos != std::string::npos) {
      size_t emuOpenEnd = block.find('>', emuPos);
      if (emuOpenEnd != std::string::npos) {
        size_t emuClose = block.find("</emulator>", emuOpenEnd);
        if (emuClose == std::string::npos) emuClose = block.size();
        emuBlock = block.substr(emuOpenEnd + 1, emuClose - emuOpenEnd - 1);
        emuEnd = emuClose + 11;
        sys.emulator = attrValue(block.substr(emuPos, emuOpenEnd - emuPos + 1), "name");
      }
    }

    if (!emuBlock.empty()) {
      std::string chosen;
      size_t corePos = 0;
      while ((corePos = emuBlock.find("<core", corePos)) != std::string::npos) {
        size_t coreOpenEnd = emuBlock.find('>', corePos);
        if (coreOpenEnd == std::string::npos) break;
        size_t coreClose = emuBlock.find("</core>", coreOpenEnd);
        if (coreClose == std::string::npos) break;
        std::string tag = emuBlock.substr(corePos, coreOpenEnd - corePos + 1);
        std::string value = trim(emuBlock.substr(coreOpenEnd + 1, coreClose - coreOpenEnd - 1));
        if (chosen.empty()) chosen = value;
        if (tag.find("default=\"true\"") != std::string::npos && !value.empty()) {
          chosen = value;
          break;
        }
        corePos = coreClose + 7;
      }
      sys.core = chosen;
      sys.hasEmulator = !sys.emulator.empty() && !sys.core.empty();
    }
    (void)emuEnd;

    systems_.push_back(sys);
  }

  std::sort(systems_.begin(), systems_.end(),
            [](const SystemInfo& a, const SystemInfo& b) { return a.name < b.name; });
  return !systems_.empty();
}

void Library::scan(SystemInfo& system) {
  if (system.scanned) return;
  system.scanned = true;
  system.games.clear();
  if (!dirExists(system.path) || system.extensions.empty()) return;

  std::unordered_map<std::string, Game> meta;
  readGamelist(system.path, &meta);

  std::vector<std::string> roms;
  walkRoms(system.path, system.extensions, 0, &roms);

  for (const std::string& rom : roms) {
    Game game;
    auto it = meta.find(rom);
    if (it != meta.end()) {
      game = it->second;
    }
    game.path = rom;
    if (game.name.empty()) game.name = stem(rom);
    if (game.image.empty() || !fileExists(game.image)) {
      std::string cover = resolveCover(system.path, rom);
      if (!cover.empty()) game.image = cover;
    }
    system.games.push_back(game);
  }

  std::sort(system.games.begin(), system.games.end(),
            [](const Game& a, const Game& b) { return toLower(a.name) < toLower(b.name); });
}

int Library::gameCount() const {
  int total = 0;
  for (const auto& s : systems_) total += static_cast<int>(s.games.size());
  return total;
}

}  // namespace fb
