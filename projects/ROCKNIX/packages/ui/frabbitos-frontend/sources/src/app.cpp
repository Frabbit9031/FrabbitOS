// SPDX-License-Identifier: GPL-3.0-or-later
#include "app.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <ctime>

#include "util.h"

namespace fb {
namespace {

enum SettingKind {
  SK_Theme = 0,
  SK_Volume,
  SK_Network,
  SK_ExitEs,
  SK_Restart,
  SK_Reboot,
  SK_Shutdown,
  SK_About,
};

std::string pad2(int value) {
  char buf[8];
  snprintf(buf, sizeof(buf), "%02d", value);
  return std::string(buf);
}

std::string currentClock() {
  time_t now = time(nullptr);
  struct tm local;
  localtime_r(&now, &local);
  return pad2(local.tm_hour) + ":" + pad2(local.tm_min);
}

std::string utf8Prefix(const std::string& value, size_t maxChars) {
  size_t count = 0;
  size_t i = 0;
  while (i < value.size() && count < maxChars) {
    unsigned char c = static_cast<unsigned char>(value[i]);
    size_t step = 1;
    if ((c & 0x80) == 0) step = 1;
    else if ((c & 0xE0) == 0xC0) step = 2;
    else if ((c & 0xF0) == 0xE0) step = 3;
    else if ((c & 0xF8) == 0xF0) step = 4;
    i += step;
    ++count;
  }
  return value.substr(0, std::min(i, value.size()));
}

std::string fitText(Renderer& r, const std::string& text, int maxWidth, int size, bool bold) {
  if (r.textWidth(text, size, bold) <= maxWidth) return text;
  std::string out;
  size_t i = 0;
  while (i < text.size()) {
    unsigned char c = static_cast<unsigned char>(text[i]);
    size_t step = 1;
    if ((c & 0xE0) == 0xC0) step = 2;
    else if ((c & 0xF0) == 0xE0) step = 3;
    else if ((c & 0xF8) == 0xF0) step = 4;
    if (i + step > text.size()) break;
    std::string next = out + text.substr(i, step);
    if (r.textWidth(next + "...", size, bold) > maxWidth) break;
    out = next;
    i += step;
  }
  return out + "...";
}

void drawBattery(Renderer& r, int x, int y, int h, int percent, bool charging, Color color) {
  int bodyH = h;
  int bodyW = static_cast<int>(bodyH * 2.0);
  SDL_Rect body{x, y, bodyW, bodyH};
  r.strokeRoundRect(body, 3, color, 2);
  if (percent > 0) {
    int fillW = static_cast<int>((bodyW - 8) * std::min(100, percent) / 100.0);
    SDL_Rect fill{x + 4, y + 4, std::max(1, fillW), bodyH - 8};
    r.fillRect(fill, charging ? Color(90, 200, 120) : color);
  }
  SDL_Rect tip{x + bodyW + 1, y + bodyH / 4, 3, bodyH / 2};
  r.fillRect(tip, color);
}

void drawWifi(Renderer& r, int x, int y, int size, bool on, Color color) {
  int bars = 3;
  for (int i = 0; i < bars; ++i) {
    int bw = std::max(3, size / 7);
    int bh = (size / 3) * (i + 1);
    SDL_Rect bar{x + i * (bw + 2), y + size - bh, bw, bh};
    r.fillRect(bar, on ? color : color.withAlpha(60));
  }
}

void drawSpeaker(Renderer& r, int x, int y, int box, Color color) {
  SDL_Rect body{x, y + box / 3, box / 3, box / 3};
  r.fillRect(body, color);
  SDL_Rect cone{x + box / 3, y, box / 3, box};
  r.fillRect(cone, color);
  for (int i = 0; i < 2; ++i) {
    SDL_Rect wave{x + box / 2 + 2 + i * 4, y + box / 4 - i * 2, 2, box / 2 + i * 4};
    r.fillRect(wave, color);
  }
}

double volumeBarValue(const DeviceStatus& status) {
  if (status.volume < 0) return 0.0;
  return std::min(1.0, status.volume / 100.0);
}

}  // namespace

bool App::init(SDL_Renderer* renderer, int width, int height) {
  width_ = width;
  height_ = height;
  if (!renderer_.init(renderer)) return false;

  unlocked_ = ThemeManager::unlocked();
  loadTheme(ThemeManager::activeId());

  clockText_ = currentClock();
  status_ = queryStatus();
  refreshVolume(&status_);

  renderer_.clear(theme_.background);
  renderer_.text("FrabbitOS", width_ / 2, height_ / 2 - 40, theme_.text, theme_.titleSize + 8, true,
                 AlignCenter);
  renderer_.text("正在加载系统列表...", width_ / 2, height_ / 2 + 10, theme_.textMuted,
                 theme_.itemSize, false, AlignCenter);
  renderer_.present();

  library_.load();
  scanAll();
  return true;
}

void App::loadTheme(const std::string& id) {
  Theme loaded;
  if (ThemeManager::load(id, &loaded)) {
    theme_ = loaded;
  }
  if (theme_.displayName.empty()) theme_.displayName = theme_.id;
  renderer_.applyTheme(theme_);
}

void App::drawScanProgress(const std::string& label, int done, int total) {
  renderer_.clear(theme_.background);
  renderer_.text("正在扫描游戏库", width_ / 2, height_ / 2 - 60, theme_.text, theme_.titleSize, true,
                 AlignCenter);
  renderer_.text(label, width_ / 2, height_ / 2 - 12, theme_.textMuted, theme_.itemSize, false,
                 AlignCenter);

  int barW = width_ / 2;
  SDL_Rect bar{width_ / 2 - barW / 2, height_ / 2 + 30, barW, 10};
  renderer_.fillRoundRect(bar, 5, theme_.surfaceAlt);
  if (total > 0) {
    SDL_Rect fill{bar.x, bar.y, static_cast<int>(barW * (static_cast<double>(done) / total)), 10};
    renderer_.fillRoundRect(fill, 5, theme_.accent);
  }
  renderer_.present();
}

void App::scanAll() {
  auto& systems = library_.systems();
  int total = static_cast<int>(systems.size());
  int done = 0;
  for (auto& system : systems) {
    drawScanProgress(system.fullname, done, total);
    library_.scan(system);
    ++done;
  }
  drawScanProgress("完成", total, total);
}

std::vector<SystemInfo*> App::visibleSystems() {
  std::vector<SystemInfo*> out;
  for (auto& system : library_.systems()) {
    if (!system.games.empty() && system.hasEmulator) out.push_back(&system);
  }
  if (out.empty()) {
    for (auto& system : library_.systems()) out.push_back(&system);
  }
  return out;
}

SystemInfo* App::currentSystem() {
  auto systems = visibleSystems();
  if (systems.empty()) return nullptr;
  if (sysIndex_ < 0) sysIndex_ = 0;
  if (sysIndex_ >= static_cast<int>(systems.size())) sysIndex_ = static_cast<int>(systems.size()) - 1;
  return systems[sysIndex_];
}

Game* App::currentGame() {
  SystemInfo* system = currentSystem();
  if (!system || system->games.empty()) return nullptr;
  if (gameIndex_ < 0) gameIndex_ = 0;
  if (gameIndex_ >= static_cast<int>(system->games.size()))
    gameIndex_ = static_cast<int>(system->games.size()) - 1;
  return &system->games[gameIndex_];
}

void App::handleEvent(const SDL_Event& event) {
  if (event.type == SDL_QUIT) {
    quit_ = true;
    return;
  }

  int action = -1;  // 0 up, 1 down, 2 left, 3 right, 4 confirm, 5 back, 6 pageL, 7 pageR, 8 menu
  if (event.type == SDL_KEYDOWN && event.key.repeat == 0) {
    switch (event.key.keysym.sym) {
      case SDLK_UP: case SDLK_w: action = 0; break;
      case SDLK_DOWN: case SDLK_s: action = 1; break;
      case SDLK_LEFT: case SDLK_a: action = 2; break;
      case SDLK_RIGHT: case SDLK_d: action = 3; break;
      case SDLK_RETURN: case SDLK_SPACE: action = 4; break;
      case SDLK_ESCAPE: case SDLK_BACKSPACE: action = 5; break;
      case SDLK_q: case SDLK_PAGEUP: action = 6; break;
      case SDLK_e: case SDLK_PAGEDOWN: action = 7; break;
      case SDLK_TAB: action = 8; break;
      case SDLK_F1: action = 9; break;
      default: break;
    }
  } else if (event.type == SDL_CONTROLLERBUTTONDOWN) {
    switch (event.cbutton.button) {
      case SDL_CONTROLLER_BUTTON_DPAD_UP: action = 0; break;
      case SDL_CONTROLLER_BUTTON_DPAD_DOWN: action = 1; break;
      case SDL_CONTROLLER_BUTTON_DPAD_LEFT: action = 2; break;
      case SDL_CONTROLLER_BUTTON_DPAD_RIGHT: action = 3; break;
      case SDL_CONTROLLER_BUTTON_A: action = 4; break;
      case SDL_CONTROLLER_BUTTON_B: action = 5; break;
      case SDL_CONTROLLER_BUTTON_LEFTSHOULDER: action = 6; break;
      case SDL_CONTROLLER_BUTTON_RIGHTSHOULDER: action = 7; break;
      case SDL_CONTROLLER_BUTTON_Y: case SDL_CONTROLLER_BUTTON_START:
      case SDL_CONTROLLER_BUTTON_BACK: action = 8; break;
      default: break;
    }
  } else if (event.type == SDL_JOYHATMOTION) {
    int v = event.jhat.value;
    if (v & SDL_HAT_UP) action = 0;
    else if (v & SDL_HAT_DOWN) action = 1;
    else if (v & SDL_HAT_LEFT) action = 2;
    else if (v & SDL_HAT_RIGHT) action = 3;
  }

  if (action < 0) return;

  if (screen_ == Screen::Dialog) {
    if (action == 2 || action == 3) {
      dialogChoice_ = dialogChoice_ == 0 ? 1 : 0;
    } else if (action == 4) {
      if (dialogChoice_ == 1 || pending_ == Pending::None) {
        if (pending_ == Pending::Shutdown) powerOff();
        else if (pending_ == Pending::Reboot) rebootDevice();
        else if (pending_ == Pending::ExitEs) exitToEmulationStation();
      }
      pending_ = Pending::None;
      screen_ = previousScreen_;
    } else if (action == 5) {
      pending_ = Pending::None;
      screen_ = previousScreen_;
    }
    return;
  }

  if (action == 8) {
    if (screen_ == Screen::Settings) {
      screen_ = Screen::Systems;
    } else {
      previousScreen_ = screen_;
      settingsIndex_ = 0;
      screen_ = Screen::Settings;
    }
    return;
  }
  if (action == 9) {
    previousScreen_ = screen_;
    settingsIndex_ = 0;
    screen_ = Screen::Settings;
    return;
  }

  switch (screen_) {
    case Screen::Systems:
      if (action <= 3) moveSelection(action == 3 ? 1 : action == 2 ? -1 : 0,
                                     action == 1 ? 1 : action == 0 ? -1 : 0);
      else if (action == 6) movePage(-1);
      else if (action == 7) movePage(1);
      else if (action == 4) {
        SystemInfo* system = currentSystem();
        if (system) {
          gameIndex_ = 0;
          gameScroll_ = 0;
          page_ = 0;
          screen_ = Screen::Games;
        }
      } else if (action == 5) {
        screen_ = Screen::Settings;
      }
      break;

    case Screen::Games:
      if (action == 0) {
        moveSelection(0, -1);
      } else if (action == 1) {
        moveSelection(0, 1);
      } else if (action == 2) {
        if (theme_.gamesLayout == "grid") moveSelection(-1, 0);
        else movePage(-1);
      } else if (action == 3) {
        if (theme_.gamesLayout == "grid") moveSelection(1, 0);
        else movePage(1);
      } else if (action == 6) {
        movePage(-1);
      } else if (action == 7) {
        movePage(1);
      } else if (action == 4) {
        activate();
      } else if (action == 5) {
        screen_ = Screen::Systems;
      }
      break;

    case Screen::Settings:
      if (action == 0 || action == 1) {
        auto items = buildSettings();
        int count = static_cast<int>(items.size());
        settingsIndex_ = std::max(0, std::min(count - 1, settingsIndex_ + (action == 1 ? 1 : -1)));
      } else if (action == 2 || action == 3) {
        auto items = buildSettings();
        if (settingsIndex_ >= 0 && settingsIndex_ < static_cast<int>(items.size()) &&
            items[settingsIndex_].kind == SK_Volume) {
          volumeStep(action == 3 ? 1 : -1);
          refreshVolume(&status_);
        }
      } else if (action == 4) {
        activate();
      } else if (action == 5) {
        screen_ = previousScreen_;
      }
      break;

    case Screen::Themes:
      if (action == 0 || action == 1) {
        auto themes = ThemeManager::list();
        int count = static_cast<int>(themes.size());
        themeIndex_ = std::max(0, std::min(count - 1, themeIndex_ + (action == 1 ? 1 : -1)));
      } else if (action == 4) {
        auto themes = ThemeManager::list();
        if (themeIndex_ >= 0 && themeIndex_ < static_cast<int>(themes.size())) {
          ThemeManager::setActiveId(themes[themeIndex_].id);
          loadTheme(themes[themeIndex_].id);
          screen_ = Screen::Settings;
        }
      } else if (action == 5) {
        screen_ = Screen::Settings;
      }
      break;

    default:
      break;
  }
}

void App::moveSelection(int dx, int dy) {
  if (screen_ == Screen::Systems) {
    int count = static_cast<int>(visibleSystems().size());
    if (count == 0) return;
    int cols = std::max(1, theme_.systemsColumns);
    int next = sysIndex_ + dx + dy * cols;
    if (next < 0) next = 0;
    if (next >= count) next = count - 1;
    sysIndex_ = next;
    int pageSize = cols * std::max(1, theme_.systemsRows);
    page_ = sysIndex_ / pageSize;
    return;
  }

  if (screen_ == Screen::Games) {
    SystemInfo* system = currentSystem();
    if (!system || system->games.empty()) return;
    int count = static_cast<int>(system->games.size());
    int step = 1;
    if (theme_.gamesLayout == "grid") {
      step = std::max(1, theme_.gamesColumns);
      int next = gameIndex_ + dx + dy * step;
      gameIndex_ = std::max(0, std::min(count - 1, next));
    } else {
      int next = gameIndex_ + dy;
      gameIndex_ = std::max(0, std::min(count - 1, next));
    }
    return;
  }
}

void App::movePage(int dir) {
  if (screen_ == Screen::Systems) {
    int count = static_cast<int>(visibleSystems().size());
    int pageSize = std::max(1, theme_.systemsColumns * theme_.systemsRows);
    int pages = std::max(1, (count + pageSize - 1) / pageSize);
    page_ = std::max(0, std::min(pages - 1, page_ + dir));
    sysIndex_ = std::min(count - 1, page_ * pageSize);
    return;
  }
  if (screen_ == Screen::Games) {
    SystemInfo* system = currentSystem();
    if (!system) return;
    int count = static_cast<int>(system->games.size());
    int pageSize = std::max(1, theme_.gamesColumns * theme_.gamesRows);
    int next = gameIndex_ + dir * pageSize;
    gameIndex_ = std::max(0, std::min(count - 1, next));
  }
}

std::vector<App::SettingItem> App::buildSettings() {
  std::vector<SettingItem> items;

  if (unlocked_) {
    SettingItem theme;
    theme.kind = SK_Theme;
    theme.label = "主题风格";
    theme.value = theme_.displayName;
    items.push_back(theme);
  }

  SettingItem volume;
  volume.kind = SK_Volume;
  volume.label = "音量";
  volume.value = status_.volume >= 0 ? std::to_string(status_.volume) + "%" : "--";
  volume.hasBar = status_.volume >= 0;
  volume.bar = volumeBarValue(status_);
  items.push_back(volume);

  SettingItem network;
  network.kind = SK_Network;
  network.label = "无线网络";
  network.value = status_.wifi ? "已连接" : "未连接";
  items.push_back(network);

  SettingItem exitEs;
  exitEs.kind = SK_ExitEs;
  exitEs.label = "切换到 EmulationStation";
  exitEs.value = "";
  items.push_back(exitEs);

  SettingItem restart;
  restart.kind = SK_Restart;
  restart.label = "重新启动前端";
  restart.value = "";
  items.push_back(restart);

  SettingItem reboot;
  reboot.kind = SK_Reboot;
  reboot.label = "重启设备";
  reboot.value = "";
  items.push_back(reboot);

  SettingItem shutdown;
  shutdown.kind = SK_Shutdown;
  shutdown.label = "关机";
  shutdown.value = "";
  items.push_back(shutdown);

  SettingItem about;
  about.kind = SK_About;
  about.label = "关于 FrabbitOS 前端";
  about.value = "v0.1";
  items.push_back(about);

  return items;
}

void App::activate() {
  if (screen_ == Screen::Games) {
    SystemInfo* system = currentSystem();
    Game* game = currentGame();
    if (system && game) {
      launchingTitle_ = game->name;
      renderLaunching(game->name);
      launchGame(*system, *game);
    }
    return;
  }

  if (screen_ == Screen::Settings) {
    auto items = buildSettings();
    if (settingsIndex_ < 0 || settingsIndex_ >= static_cast<int>(items.size())) return;
    switch (items[settingsIndex_].kind) {
      case SK_Theme: {
        auto themes = ThemeManager::list();
        themeIndex_ = 0;
        for (size_t i = 0; i < themes.size(); ++i) {
          if (themes[i].id == theme_.id) themeIndex_ = static_cast<int>(i);
        }
        screen_ = Screen::Themes;
        break;
      }
      case SK_Volume:
        volumeStep(1);
        refreshVolume(&status_);
        break;
      case SK_Network:
        break;
      case SK_ExitEs:
        previousScreen_ = Screen::Settings;
        dialogTitle_ = "切换到 EmulationStation";
        dialogBody_ = "将关闭当前前端并启动原始界面。";
        pending_ = Pending::ExitEs;
        dialogChoice_ = 0;
        screen_ = Screen::Dialog;
        break;
      case SK_Restart:
        restartFrontend();
        break;
      case SK_Reboot:
        previousScreen_ = Screen::Settings;
        dialogTitle_ = "重启设备";
        dialogBody_ = "确定要重启吗？";
        pending_ = Pending::Reboot;
        dialogChoice_ = 0;
        screen_ = Screen::Dialog;
        break;
      case SK_Shutdown:
        previousScreen_ = Screen::Settings;
        dialogTitle_ = "关机";
        dialogBody_ = "确定要关机吗？";
        pending_ = Pending::Shutdown;
        dialogChoice_ = 0;
        screen_ = Screen::Dialog;
        break;
      case SK_About:
        previousScreen_ = Screen::Settings;
        dialogTitle_ = "关于";
        dialogBody_ = "FrabbitOS 原生前端 v0.1\n内核固定，主题包可替换。";
        pending_ = Pending::None;
        dialogChoice_ = 1;
        screen_ = Screen::Dialog;
        break;
      default:
        break;
    }
  }
}

void App::goBack() {
  if (screen_ == Screen::Games) screen_ = Screen::Systems;
  else if (screen_ == Screen::Themes) screen_ = Screen::Settings;
}

void App::update(Uint32 dt) {
  (void)dt;
  Uint32 now = SDL_GetTicks();
  if (now - lastClockTick_ > 15000 || lastClockTick_ == 0) {
    clockText_ = currentClock();
    lastClockTick_ = now;
  }
  if (now - lastStatusTick_ > 5000) {
    DeviceStatus fresh = queryStatus();
    fresh.volume = status_.volume;
    status_ = fresh;
    lastStatusTick_ = now;
  }
}

void App::render() {
  renderer_.clear(theme_.background);
  if (!theme_.wallpaper.empty()) {
    SDL_Rect full{0, 0, width_, height_};
    renderer_.image(theme_.wallpaper, full, 0, true);
  }

  int top = 0;
  if (theme_.showTopbar) {
    renderTopbar();
    top = theme_.topbarHeight;
  }

  switch (screen_) {
    case Screen::Systems:
      renderSystems();
      break;
    case Screen::Games:
      renderGames();
      break;
    case Screen::Settings:
      renderSettings();
      break;
    case Screen::Themes:
      renderThemes();
      break;
    case Screen::Dialog:
      if (previousScreen_ == Screen::Games) renderGames();
      else if (previousScreen_ == Screen::Themes) renderThemes();
      else renderSettings();
      renderDialog();
      break;
  }

  (void)top;
  renderFooter();
  renderer_.present();
}

void App::renderTopbar() {
  int th = theme_.topbarHeight;
  SDL_Rect bar{0, 0, width_, th};
  renderer_.fillRect(bar, theme_.surface);
  SDL_Rect line{0, th - 1, width_, 1};
  renderer_.fillRect(line, theme_.border);

  int cy = th / 2;
  if (!theme_.logo.empty() && fileExists(theme_.logo)) {
    int logoH = th - 20;
    SDL_Rect logo{20, 10, logoH * 3, logoH};
    renderer_.image(theme_.logo, logo, 0, false);
  } else {
    std::string brand = theme_.title.empty() ? "FrabbitOS" : theme_.title;
    int fontH = renderer_.lineHeight(theme_.itemSize + 2);
    renderer_.text(brand, 22, cy - fontH / 2, theme_.text, theme_.itemSize + 2, true);
  }

  int clockH = renderer_.lineHeight(theme_.itemSize + 2);
  renderer_.text(clockText_, width_ / 2, cy - clockH / 2, theme_.text, theme_.itemSize + 2, true,
                 AlignCenter);

  int x = width_ - 24;
  if (status_.volume >= 0) {
    drawSpeaker(renderer_, x - 20, cy - 11, 22, theme_.textMuted);
    x -= 34;
  }
  drawWifi(renderer_, x - 24, cy - 11, 22, status_.wifi, theme_.text);
  x -= 40;

  std::string batteryText = status_.batteryPercent >= 0
                                ? std::to_string(status_.batteryPercent) + "%"
                                : std::string("--");
  int textW = renderer_.textWidth(batteryText, theme_.smallSize + 1, false);
  int textH = renderer_.lineHeight(theme_.smallSize + 1);
  renderer_.text(batteryText, x, cy - textH / 2, theme_.text, theme_.smallSize + 1, false,
                 AlignRight);
  drawBattery(renderer_, x - textW - 42, cy - 9, 16, status_.batteryPercent, status_.charging,
              theme_.text);
}

void App::renderFooter() {
  int footerH = 44;
  SDL_Rect bar{0, height_ - footerH, width_, footerH};
  renderer_.fillRect(bar, theme_.surfaceAlt);

  std::string hint = "A 确定    B 返回    L/R 翻页    Y 菜单";
  int fontH = renderer_.lineHeight(theme_.smallSize);
  renderer_.text(hint, 24, height_ - footerH / 2 - fontH / 2, theme_.textMuted, theme_.smallSize,
                 false);

  std::string right;
  if (screen_ == Screen::Systems) {
    auto systems = visibleSystems();
    int pageSize = std::max(1, theme_.systemsColumns * theme_.systemsRows);
    int pages = std::max(1, (static_cast<int>(systems.size()) + pageSize - 1) / pageSize);
    right = "第 " + std::to_string(page_ + 1) + " / " + std::to_string(pages) + " 页";
  } else if (screen_ == Screen::Games) {
    SystemInfo* system = currentSystem();
    if (system) {
      right = std::to_string(gameIndex_ + 1) + " / " + std::to_string(system->games.size());
    }
  }
  if (!right.empty()) {
    renderer_.text(right, width_ - 24, height_ - footerH / 2 - fontH / 2, theme_.textMuted,
                   theme_.smallSize, false, AlignRight);
  }
}

void App::renderSystemTile(const SDL_Rect& rect, const SystemInfo& system, bool selected) {
  Color bg = selected ? theme_.surfaceAlt : theme_.surface;
  renderer_.fillRoundRect(rect, theme_.tileRadius, bg);
  if (selected) {
    renderer_.strokeRoundRect(rect, theme_.tileRadius, theme_.accent, 3);
  } else {
    renderer_.strokeRoundRect(rect, theme_.tileRadius, theme_.border.withAlpha(90), 1);
  }

  int labelH = theme_.systemsShowLabels ? 36 : 0;
  SDL_Rect icon{rect.x + 14, rect.y + 14, rect.w - 28, rect.h - 28 - labelH};

  std::string iconPath = joinPath(theme_.dir, "icons/" + system.name + ".png");
  if (fileExists(iconPath)) {
    renderer_.image(iconPath, icon, 0, false);
  } else {
    std::string glyph = utf8Prefix(system.fullname, 2);
    int glyphSize = std::max(24, std::min(icon.h / 2, icon.w / 3));
    int glyphH = renderer_.lineHeight(glyphSize);
    renderer_.text(glyph, icon.x + icon.w / 2, icon.y + icon.h / 2 - glyphH / 2,
                   selected ? theme_.accent : theme_.text, glyphSize, true, AlignCenter);
    int countSize = std::max(11, theme_.smallSize - 2);
    std::string count = std::to_string(system.games.size()) + " 款游戏";
    int countH = renderer_.lineHeight(countSize);
    renderer_.text(count, icon.x + icon.w / 2, icon.y + icon.h / 2 + glyphH / 3,
                   theme_.textMuted, countSize, false, AlignCenter);
    (void)countH;
  }

  if (theme_.systemsShowLabels) {
    std::string label = fitText(renderer_, system.fullname, rect.w - 20, theme_.smallSize + 1, true);
    int textH = renderer_.lineHeight(theme_.smallSize + 1);
    renderer_.text(label, rect.x + rect.w / 2, rect.y + rect.h - labelH + 4,
                   selected ? theme_.accent : theme_.text, theme_.smallSize + 1, true,
                   AlignCenter);
    (void)textH;
  }
}

void App::renderSystems() {
  auto systems = visibleSystems();
  if (systems.empty()) {
    renderer_.text("没有找到游戏系统，请检查 /storage/roms", width_ / 2, height_ / 2,
                   theme_.textMuted, theme_.itemSize, false, AlignCenter);
    return;
  }

  int top = (theme_.showTopbar ? theme_.topbarHeight : 0) + 20;
  int bottom = height_ - 44 - 16;
  int areaX = 48;
  int areaW = width_ - 96;
  int areaH = bottom - top;

  if (theme_.systemsLayout == "carousel") {
    int centerW = std::min(areaW / 3, areaH - 80);
    int centerH = centerW;
    int centerY = top + (areaH - centerH) / 2;
    int offsets[3] = {-1, 0, 1};
    for (int slot : offsets) {
      int index = sysIndex_ + slot;
      if (index < 0 || index >= static_cast<int>(systems.size())) continue;
      int size = slot == 0 ? centerW : static_cast<int>(centerW * 0.72);
      int x = width_ / 2 - size / 2 + slot * static_cast<int>(centerW * 0.86);
      int y = centerY + (centerH - size) / 2;
      renderSystemTile(SDL_Rect{x, y, size, size}, *systems[index], slot == 0);
    }
    return;
  }

  int cols = std::max(1, theme_.systemsColumns);
  int rows = std::max(1, theme_.systemsRows);
  int gap = theme_.systemsGap;
  int cellW = (areaW - gap * (cols - 1)) / cols;
  int cellH = (areaH - gap * (rows - 1)) / rows;
  int pageSize = cols * rows;
  int start = page_ * pageSize;

  for (int i = 0; i < pageSize; ++i) {
    int index = start + i;
    if (index >= static_cast<int>(systems.size())) break;
    int col = i % cols;
    int row = i / cols;
    int x = areaX + col * (cellW + gap);
    int y = top + row * (cellH + gap);
    bool selected = index == sysIndex_;
    SDL_Rect rect{x, y, cellW, cellH};
    if (selected && theme_.selectionScale) {
      rect.x -= 4;
      rect.y -= 4;
      rect.w += 8;
      rect.h += 8;
    }
    renderSystemTile(rect, *systems[index], selected);
  }
}

void App::renderGameRow(const SDL_Rect& rect, const Game& game, bool selected) {
  Color bg = selected ? theme_.surfaceAlt : theme_.surface.withAlpha(theme_.surface.a);
  renderer_.fillRoundRect(rect, 10, bg);
  if (selected) renderer_.strokeRoundRect(rect, 10, theme_.accent, 2);

  std::string label = fitText(renderer_, game.name, rect.w - 32, theme_.itemSize, false);
  int textH = renderer_.lineHeight(theme_.itemSize);
  renderer_.text(label, rect.x + 16, rect.y + rect.h / 2 - textH / 2,
                 selected ? theme_.text : theme_.text, theme_.itemSize, false);

  if (selected) {
    SDL_Rect dot{rect.x + 6, rect.y + rect.h / 2 - 2, 4, 4};
    renderer_.fillRoundRect(dot, 2, theme_.accent);
  }
}

void App::renderCoverTile(const SDL_Rect& rect, const Game& game, bool selected) {
  int labelH = 40;
  SDL_Rect cover{rect.x, rect.y, rect.w, rect.h - labelH};
  renderer_.fillRoundRect(cover, theme_.coverRadius, theme_.surface);
  if (!game.image.empty()) {
    renderer_.image(game.image, cover, theme_.coverRadius, true);
  } else {
    int glyphH = renderer_.lineHeight(theme_.itemSize);
    renderer_.text(utf8Prefix(game.name, 2), cover.x + cover.w / 2,
                   cover.y + cover.h / 2 - glyphH / 2, theme_.textMuted, theme_.itemSize, true,
                   AlignCenter);
  }
  if (selected) renderer_.strokeRoundRect(cover, theme_.coverRadius, theme_.accent, 3);
  else renderer_.strokeRoundRect(cover, theme_.coverRadius, theme_.border.withAlpha(80), 1);

  std::string label = fitText(renderer_, game.name, rect.w - 8, theme_.smallSize, false);
  renderer_.text(label, rect.x + rect.w / 2, rect.y + rect.h - labelH + 8,
                 selected ? theme_.accent : theme_.text, theme_.smallSize, false, AlignCenter);
}

void App::renderGames() {
  SystemInfo* system = currentSystem();
  if (!system) {
    renderer_.text("没有可用的游戏系统", width_ / 2, height_ / 2, theme_.textMuted, theme_.itemSize,
                   false, AlignCenter);
    return;
  }

  int top = (theme_.showTopbar ? theme_.topbarHeight : 0) + 22;
  int bottom = height_ - 44 - 16;

  int titleH = renderer_.lineHeight(theme_.titleSize);
  renderer_.text(system->fullname, 48, top - 4, theme_.text, theme_.titleSize, true);
  renderer_.text(std::to_string(system->games.size()) + " 款游戏", width_ - 48, top,
                 theme_.textMuted, theme_.smallSize, false, AlignRight);
  top += titleH + 12;

  int areaH = bottom - top;
  if (system->games.empty()) {
    renderer_.text("这个系统还没有游戏", width_ / 2, top + areaH / 2, theme_.textMuted,
                   theme_.itemSize, false, AlignCenter);
    return;
  }

  if (theme_.gamesLayout == "grid") {
    int cols = std::max(1, theme_.gamesColumns);
    int rows = std::max(1, theme_.gamesRows);
    int gap = theme_.gamesGap;
    int areaW = width_ - 96;
    int cellW = (areaW - gap * (cols - 1)) / cols;
    int cellH = (areaH - gap * (rows - 1)) / rows;
    int pageSize = cols * rows;
    int start = (gameIndex_ / pageSize) * pageSize;
    for (int i = 0; i < pageSize; ++i) {
      int index = start + i;
      if (index >= static_cast<int>(system->games.size())) break;
      int col = i % cols;
      int row = i / cols;
      SDL_Rect rect{48 + col * (cellW + gap), top + row * (cellH + gap), cellW, cellH};
      renderCoverTile(rect, system->games[index], index == gameIndex_);
    }
    return;
  }

  bool preview = theme_.gamesShowPreview;
  int listX = 48;
  int listW = preview ? static_cast<int>(width_ * 0.54) : width_ - 96;
  int rowH = 62;
  int visibleRows = std::max(3, areaH / rowH);
  int pageSize = visibleRows;
  int start = (gameIndex_ / pageSize) * pageSize;

  for (int i = 0; i < visibleRows; ++i) {
    int index = start + i;
    if (index >= static_cast<int>(system->games.size())) break;
    SDL_Rect row{listX, top + i * rowH, listW, rowH - 8};
    renderGameRow(row, system->games[index], index == gameIndex_);
  }

  if (preview) {
    Game* game = currentGame();
    int panelX = width_ - 48 - 320;
    int panelW = 320;
    SDL_Rect cover{panelX, top, panelW, std::min(420, areaH - 120)};
    renderer_.fillRoundRect(cover, theme_.coverRadius, theme_.surface);
    if (game && !game->image.empty()) {
      renderer_.image(game->image, cover, theme_.coverRadius, true);
    } else if (game) {
      int glyphH = renderer_.lineHeight(theme_.titleSize);
      renderer_.text(utf8Prefix(game->name, 2), cover.x + cover.w / 2,
                     cover.y + cover.h / 2 - glyphH / 2, theme_.textMuted, theme_.titleSize, true,
                     AlignCenter);
    }
    renderer_.strokeRoundRect(cover, theme_.coverRadius, theme_.border.withAlpha(90), 1);

    if (game) {
      int y = cover.y + cover.h + 16;
      std::string name = fitText(renderer_, game->name, panelW, theme_.itemSize, true);
      renderer_.text(name, panelX, y, theme_.text, theme_.itemSize, true);
      y += renderer_.lineHeight(theme_.itemSize) + 4;
      renderer_.text(system->fullname, panelX, y, theme_.textMuted, theme_.smallSize, false);
      y += renderer_.lineHeight(theme_.smallSize) + 12;
      renderer_.fillRoundRect(SDL_Rect{panelX, y, 130, 38}, 19, theme_.accent);
      int hintH = renderer_.lineHeight(theme_.smallSize + 1);
      renderer_.text("A 开始游戏", panelX + 65, y + 19 - hintH / 2, theme_.accentText,
                     theme_.smallSize + 1, true, AlignCenter);
    }
  }
}

void App::renderSettingRow(const SDL_Rect& rect, const std::string& label,
                           const std::string& value, bool selected, bool hasBar, double bar) {
  renderer_.fillRoundRect(rect, 12, selected ? theme_.surfaceAlt : theme_.surface);
  if (selected) renderer_.strokeRoundRect(rect, 12, theme_.accent, 2);

  int textH = renderer_.lineHeight(theme_.itemSize);
  renderer_.text(label, rect.x + 22, rect.y + (hasBar ? 10 : rect.h / 2 - textH / 2),
                 theme_.text, theme_.itemSize, false);

  if (!value.empty()) {
    renderer_.text(value, rect.x + rect.w - 22, rect.y + rect.h / 2 - textH / 2,
                   selected ? theme_.accent : theme_.textMuted, theme_.itemSize, false,
                   AlignRight);
  }

  if (hasBar) {
    SDL_Rect track{rect.x + 22, rect.y + rect.h - 18, rect.w - 44, 6};
    renderer_.fillRoundRect(track, 3, theme_.surfaceAlt);
    SDL_Rect fill{track.x, track.y, static_cast<int>(track.w * bar), 6};
    renderer_.fillRoundRect(fill, 3, theme_.accent);
  }
}

void App::renderSettings() {
  int top = (theme_.showTopbar ? theme_.topbarHeight : 0) + 22;
  int titleH = renderer_.lineHeight(theme_.titleSize);
  renderer_.text("设置", 48, top - 4, theme_.text, theme_.titleSize, true);
  top += titleH + 16;

  auto items = buildSettings();
  int rowH = 66;
  int maxRows = (height_ - 44 - 16 - top) / rowH;
  int start = 0;
  if (settingsIndex_ >= maxRows) start = settingsIndex_ - maxRows + 1;

  for (int i = 0; i < maxRows && start + i < static_cast<int>(items.size()); ++i) {
    int index = start + i;
    const SettingItem& item = items[index];
    SDL_Rect row{48, top + i * rowH, width_ - 96, rowH - 10};
    renderSettingRow(row, item.label, item.value, index == settingsIndex_, item.hasBar, item.bar);
  }

  if (unlocked_) {
    renderer_.text("开发者模式已解锁：可切换主题", width_ - 48, height_ - 76, theme_.accent,
                   theme_.smallSize, false, AlignRight);
  }
}

void App::renderThemes() {
  int top = (theme_.showTopbar ? theme_.topbarHeight : 0) + 22;
  int titleH = renderer_.lineHeight(theme_.titleSize);
  renderer_.text("主题风格", 48, top - 4, theme_.text, theme_.titleSize, true);
  renderer_.text("按 A 应用", width_ - 48, top + 4, theme_.textMuted, theme_.smallSize, false,
                 AlignRight);
  top += titleH + 16;

  auto themes = ThemeManager::list();
  int rowH = 66;
  int maxRows = (height_ - 44 - 16 - top) / rowH;
  int start = 0;
  if (themeIndex_ >= maxRows) start = themeIndex_ - maxRows + 1;

  for (int i = 0; i < maxRows && start + i < static_cast<int>(themes.size()); ++i) {
    int index = start + i;
    const ThemeInfo& info = themes[index];
    SDL_Rect row{48, top + i * rowH, width_ - 96, rowH - 10};
    bool selected = index == themeIndex_;
    renderer_.fillRoundRect(row, 12, selected ? theme_.surfaceAlt : theme_.surface);
    if (selected) renderer_.strokeRoundRect(row, 12, theme_.accent, 2);

    int textH = renderer_.lineHeight(theme_.itemSize);
    renderer_.text(info.name, row.x + 22, row.y + row.h / 2 - textH / 2, theme_.text,
                   theme_.itemSize, false);
    if (info.id == theme_.id) {
      renderer_.text("使用中", row.x + row.w - 22, row.y + row.h / 2 - textH / 2, theme_.accent,
                     theme_.smallSize, false, AlignRight);
    }
  }
}

void App::renderDialog() {
  SDL_Rect overlay{0, 0, width_, height_};
  renderer_.fillRect(overlay, Color(0, 0, 0, 150));

  int panelW = 560;
  int panelH = 240;
  SDL_Rect panel{width_ / 2 - panelW / 2, height_ / 2 - panelH / 2, panelW, panelH};
  renderer_.fillRoundRect(panel, 20, theme_.surface);
  renderer_.strokeRoundRect(panel, 20, theme_.border, 1);

  renderer_.text(dialogTitle_, panel.x + 32, panel.y + 28, theme_.text, theme_.titleSize, true);

  int y = panel.y + 28 + renderer_.lineHeight(theme_.titleSize) + 14;
  size_t pos = 0;
  while (pos <= dialogBody_.size()) {
    size_t nl = dialogBody_.find('\n', pos);
    if (nl == std::string::npos) nl = dialogBody_.size();
    renderer_.text(dialogBody_.substr(pos, nl - pos), panel.x + 32, y, theme_.textMuted,
                   theme_.smallSize + 2, false);
    y += renderer_.lineHeight(theme_.smallSize + 2) + 4;
    if (nl == dialogBody_.size()) break;
    pos = nl + 1;
  }

  int buttonY = panel.y + panelH - 68;
  int buttonW = 160;
  int buttonH = 44;
  int gap = 24;
  int totalW = buttonW * 2 + gap;
  int startX = panel.x + panelW / 2 - totalW / 2;

  for (int i = 0; i < 2; ++i) {
    SDL_Rect btn{startX + i * (buttonW + gap), buttonY, buttonW, buttonH};
    bool active = dialogChoice_ == i;
    renderer_.fillRoundRect(btn, 22, active ? theme_.accent : theme_.surfaceAlt);
    int textH = renderer_.lineHeight(theme_.smallSize + 2);
    renderer_.text(i == 0 ? "取消" : "确定", btn.x + btn.w / 2, btn.y + btn.h / 2 - textH / 2,
                   active ? theme_.accentText : theme_.text, theme_.smallSize + 2, true,
                   AlignCenter);
  }
}

void App::renderLaunching(const std::string& title) {
  renderer_.clear(theme_.background);
  renderer_.text("正在启动", width_ / 2, height_ / 2 - 40, theme_.text, theme_.titleSize, true,
                 AlignCenter);
  renderer_.text(title, width_ / 2, height_ / 2 + 4, theme_.textMuted, theme_.itemSize, false,
                 AlignCenter);
  renderer_.present();
}

}  // namespace fb
