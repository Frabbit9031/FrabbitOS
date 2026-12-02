// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <cstdint>
#include <string>
#include <vector>

namespace fb {

struct Color {
  uint8_t r = 0, g = 0, b = 0, a = 255;
  Color() = default;
  Color(int rr, int gg, int bb, int aa = 255)
      : r(static_cast<uint8_t>(rr)), g(static_cast<uint8_t>(gg)),
        b(static_cast<uint8_t>(bb)), a(static_cast<uint8_t>(aa)) {}
  static Color hex(const std::string& value, Color fallback);
  Color withAlpha(int alpha) const { return Color(r, g, b, alpha); }
};

struct Theme {
  std::string id;
  std::string displayName;
  std::string dir;

  // background
  Color background{18, 20, 26};
  Color backgroundAlt{26, 29, 38};
  std::string wallpaper;  // optional background image (absolute path)

  // palette
  Color surface{30, 34, 44};
  Color surfaceAlt{40, 45, 58};
  Color text{238, 240, 246};
  Color textMuted{150, 156, 170};
  Color accent{40, 199, 111};
  Color accentText{12, 18, 14};
  Color border{58, 64, 80};

  // top bar
  bool showTopbar = true;
  int topbarHeight = 56;
  std::string logo;   // optional logo image
  std::string title;  // fallback brand text

  // systems screen
  std::string systemsLayout = "grid";  // grid | carousel
  int systemsColumns = 4;
  int systemsRows = 2;
  int systemsGap = 14;
  int tileRadius = 18;
  bool systemsShowLabels = true;

  // games screen
  std::string gamesLayout = "list";  // list | grid
  int gamesColumns = 3;
  int gamesRows = 2;
  int gamesGap = 16;
  int coverRadius = 12;
  bool gamesShowPreview = true;

  // typography
  int titleSize = 26;
  int itemSize = 20;
  int smallSize = 15;
  std::string fontRegular;
  std::string fontBold;

  bool selectionScale = true;
};

struct ThemeInfo {
  std::string id;
  std::string name;
  std::string dir;
};

// Theme packs are locked in release builds: only the theme baked at build
// time is visible. A secret unlock file enables the picker for the developer.
class ThemeManager {
 public:
  static std::string bundledDir();
  static std::string userDir();
  static bool unlocked();

  static std::vector<ThemeInfo> list();
  static bool load(const std::string& id, Theme* out);
  static std::string activeId();
  static bool setActiveId(const std::string& id);
};

}  // namespace fb
