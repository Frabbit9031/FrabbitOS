// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <string>
#include <vector>

#include <SDL.h>

#include "launcher.h"
#include "library.h"
#include "render.h"
#include "theme.h"

namespace fb {

class App {
 public:
  bool init(SDL_Renderer* renderer, int width, int height);
  void handleEvent(const SDL_Event& event);
  void update(Uint32 dt);
  void render();
  bool quitRequested() const { return quit_; }

 private:
  enum class Screen { Systems, Games, Settings, Themes, Dialog };
  enum class Pending { None, Shutdown, Reboot, ExitEs };

  struct SettingItem {
    int kind = 0;
    std::string label;
    std::string value;
    bool hasBar = false;
    double bar = 0.0;
  };

  std::vector<SettingItem> buildSettings();

  void loadTheme(const std::string& id);
  void scanAll();
  void drawScanProgress(const std::string& label, int done, int total);

  void moveSelection(int dx, int dy);
  void movePage(int dir);
  void activate();
  void goBack();

  void renderTopbar();
  void renderFooter();
  void renderSystems();
  void renderGames();
  void renderSettings();
  void renderThemes();
  void renderDialog();
  void renderLaunching(const std::string& title);

  void renderSystemTile(const SDL_Rect& rect, const SystemInfo& system, bool selected);
  void renderGameRow(const SDL_Rect& rect, const Game& game, bool selected);
  void renderCoverTile(const SDL_Rect& rect, const Game& game, bool selected);
  void renderSettingRow(const SDL_Rect& rect, const std::string& label,
                        const std::string& value, bool selected, bool hasBar, double bar);

  std::vector<SystemInfo*> visibleSystems();
  SystemInfo* currentSystem();
  Game* currentGame();
  int visibleGridCount() const { return theme_.systemsColumns * theme_.systemsRows; }

  Renderer renderer_;
  Library library_;
  Theme theme_;
  DeviceStatus status_;
  std::string clockText_;
  Uint32 lastClockTick_ = 0;
  Uint32 lastStatusTick_ = 0;

  int width_ = 1024;
  int height_ = 768;

  Screen screen_ = Screen::Systems;
  Screen previousScreen_ = Screen::Systems;
  int sysIndex_ = 0;
  int gameIndex_ = 0;
  int gameScroll_ = 0;
  int settingsIndex_ = 0;
  int themeIndex_ = 0;
  int page_ = 0;
  bool quit_ = false;

  std::string dialogTitle_;
  std::string dialogBody_;
  Pending pending_ = Pending::None;
  int dialogChoice_ = 0;

  bool unlocked_ = false;
  std::string launchingTitle_;
};

}  // namespace fb
