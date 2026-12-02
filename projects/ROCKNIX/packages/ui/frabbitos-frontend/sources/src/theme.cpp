// SPDX-License-Identifier: GPL-3.0-or-later
#include "theme.h"

#include <cstdio>
#include <cstdlib>
#include <sys/stat.h>

#include "json.h"
#include "util.h"

#ifndef FRABBITS_DEFAULT_THEME
#define FRABBITS_DEFAULT_THEME "3ds"
#endif

#ifndef FRABBITS_UNLOCK_TOKEN
#define FRABBITS_UNLOCK_TOKEN "FRABBITS-DEV-2026"
#endif

namespace fb {
namespace {

std::string normalizeId(const std::string& id) {
  if (id.empty()) return FRABBITS_DEFAULT_THEME;
  return id;
}

bool readThemeFile(const std::string& themeDir, Theme* out) {
  std::string path = joinPath(themeDir, "theme.json");
  if (!fileExists(path)) return false;
  bool ok = false;
  Json root = Json::parse(readFile(path), &ok);
  if (!ok || !root.isObject()) return false;

  out->dir = themeDir;
  out->displayName = root["name"].asString(baseName(themeDir));

  auto color = [&root](const char* key, Color fallback) {
    const Json& c = root["colors"][key];
    return c.type == Json::String ? Color::hex(c.text, fallback) : fallback;
  };

  out->background = color("background", out->background);
  out->backgroundAlt = color("backgroundAlt", out->backgroundAlt);
  out->surface = color("surface", out->surface);
  out->surfaceAlt = color("surfaceAlt", out->surfaceAlt);
  out->text = color("text", out->text);
  out->textMuted = color("textMuted", out->textMuted);
  out->accent = color("accent", out->accent);
  out->accentText = color("accentText", out->accentText);
  out->border = color("border", out->border);

  std::string bg = root["backgroundImage"].asString();
  if (!bg.empty()) out->wallpaper = joinPath(themeDir, bg);

  const Json& top = root["topbar"];
  if (top.isObject()) {
    out->showTopbar = top["enabled"].asBool(out->showTopbar);
    out->topbarHeight = top["height"].asInt(out->topbarHeight);
    std::string logo = top["logo"].asString();
    if (!logo.empty()) out->logo = joinPath(themeDir, logo);
    out->title = top["title"].asString(out->title);
  }

  const Json& fonts = root["fonts"];
  if (fonts.isObject()) {
    std::string reg = fonts["regular"].asString();
    std::string bold = fonts["bold"].asString();
    if (!reg.empty()) out->fontRegular = joinPath(themeDir, reg);
    if (!bold.empty()) out->fontBold = joinPath(themeDir, bold);
    out->titleSize = fonts["titleSize"].asInt(out->titleSize);
    out->itemSize = fonts["itemSize"].asInt(out->itemSize);
    out->smallSize = fonts["smallSize"].asInt(out->smallSize);
  }

  const Json& systems = root["systems"];
  if (systems.isObject()) {
    out->systemsLayout = systems["layout"].asString(out->systemsLayout);
    out->systemsColumns = systems["columns"].asInt(out->systemsColumns);
    out->systemsRows = systems["rows"].asInt(out->systemsRows);
    out->systemsGap = systems["gap"].asInt(out->systemsGap);
    out->tileRadius = systems["radius"].asInt(out->tileRadius);
    out->systemsShowLabels = systems["labels"].asBool(out->systemsShowLabels);
  }

  const Json& games = root["games"];
  if (games.isObject()) {
    out->gamesLayout = games["layout"].asString(out->gamesLayout);
    out->gamesColumns = games["columns"].asInt(out->gamesColumns);
    out->gamesRows = games["rows"].asInt(out->gamesRows);
    out->gamesGap = games["gap"].asInt(out->gamesGap);
    out->coverRadius = games["radius"].asInt(out->coverRadius);
    out->gamesShowPreview = games["preview"].asBool(out->gamesShowPreview);
  }

  out->selectionScale = root["selectionScale"].asBool(out->selectionScale);

  if (out->systemsColumns < 1) out->systemsColumns = 1;
  if (out->systemsRows < 1) out->systemsRows = 1;
  if (out->gamesColumns < 1) out->gamesColumns = 1;
  if (out->gamesRows < 1) out->gamesRows = 1;
  return true;
}

void appendThemesFrom(const std::string& baseDir, std::vector<ThemeInfo>* out) {
  for (const std::string& entry : listDir(baseDir)) {
    std::string dir = joinPath(baseDir, entry);
    if (!dirExists(dir)) continue;
    if (!fileExists(joinPath(dir, "theme.json"))) continue;

    bool duplicate = false;
    for (const auto& t : *out) {
      if (t.id == entry) {
        duplicate = true;
        break;
      }
    }
    if (duplicate) continue;

    ThemeInfo info;
    info.id = entry;
    info.dir = dir;
    bool ok = false;
    Json root = Json::parse(readFile(joinPath(dir, "theme.json")), &ok);
    info.name = (ok && root.isObject()) ? root["name"].asString(entry) : entry;
    out->push_back(info);
  }
}

}  // namespace

Color Color::hex(const std::string& value, Color fallback) {
  std::string v = trim(value);
  if (!v.empty() && v[0] == '#') v = v.substr(1);
  if (v.size() != 6 && v.size() != 8) return fallback;
  auto byteAt = [&v](size_t pos) {
    return static_cast<int>(strtol(v.substr(pos, 2).c_str(), nullptr, 16));
  };
  Color c(byteAt(0), byteAt(2), byteAt(4), v.size() == 8 ? byteAt(6) : 255);
  return c;
}

std::string ThemeManager::bundledDir() {
  return joinPath(dataDir(), "themes");
}

std::string ThemeManager::userDir() {
  return joinPath(configDir(), "themes");
}

bool ThemeManager::unlocked() {
  std::string tokenFile = joinPath(configDir(), ".unlock");
  if (!fileExists(tokenFile)) return false;
  return trim(readFile(tokenFile)) == FRABBITS_UNLOCK_TOKEN;
}

std::vector<ThemeInfo> ThemeManager::list() {
  std::vector<ThemeInfo> out;
  if (unlocked()) {
    appendThemesFrom(userDir(), &out);
  }
  appendThemesFrom(bundledDir(), &out);
  return out;
}

bool ThemeManager::load(const std::string& id, Theme* out) {
  std::string wanted = normalizeId(id);
  if (unlocked()) {
    if (readThemeFile(joinPath(userDir(), wanted), out)) {
      out->id = wanted;
      return true;
    }
  }
  if (readThemeFile(joinPath(bundledDir(), wanted), out)) {
    out->id = wanted;
    return true;
  }
  if (readThemeFile(joinPath(bundledDir(), FRABBITS_DEFAULT_THEME), out)) {
    out->id = FRABBITS_DEFAULT_THEME;
    return true;
  }
  return false;
}

std::string ThemeManager::activeId() {
  if (unlocked()) {
    std::string cfgPath = joinPath(configDir(), "config.json");
    if (fileExists(cfgPath)) {
      bool ok = false;
      Json root = Json::parse(readFile(cfgPath), &ok);
      if (ok && root.isObject()) {
        std::string id = root["theme"].asString();
        if (!id.empty()) return id;
      }
    }
  }
  return FRABBITS_DEFAULT_THEME;
}

bool ThemeManager::setActiveId(const std::string& id) {
  if (!unlocked()) return false;
  std::string dir = configDir();
  mkdir(dir.c_str(), 0755);
  std::string cfgPath = joinPath(dir, "config.json");
  std::string payload = "{\n  \"theme\": \"" + id + "\"\n}\n";
  return writeFile(cfgPath, payload);
}

}  // namespace fb
