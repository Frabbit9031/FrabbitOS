// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <map>
#include <string>
#include <vector>

#include <SDL.h>

#include "theme.h"

namespace fb {

enum TextAlign { AlignLeft = 0, AlignCenter = 1, AlignRight = 2 };

class Renderer {
 public:
  ~Renderer();

  bool init(SDL_Renderer* renderer);
  void applyTheme(const Theme& theme);
  const Theme& theme() const { return theme_; }

  void clear(Color color);
  void present();
  void fillRect(const SDL_Rect& r, Color color);
  void fillRoundRect(const SDL_Rect& r, int radius, Color color);
  void strokeRoundRect(const SDL_Rect& r, int radius, Color color, int thickness);

  void text(const std::string& value, int x, int y, Color color, int size, bool bold,
            TextAlign align = AlignLeft);
  int textWidth(const std::string& value, int size, bool bold);
  int lineHeight(int size);

  void image(const std::string& path, const SDL_Rect& dst, int radius = 0, bool cover = false);
  void gradientRect(const SDL_Rect& r, Color top, Color bottom);

 private:
  struct FontEntry {
    void* font = nullptr;  // TTF_Font*
  };
  struct TextEntry {
    SDL_Texture* texture = nullptr;
    int w = 0;
    int h = 0;
  };
  struct ImageEntry {
    SDL_Texture* texture = nullptr;
    int w = 0;
    int h = 0;
    bool failed = false;
  };

  void* fontFor(int size, bool bold);
  std::string resolveFont(bool bold) const;
  void clearTextCache();

  SDL_Renderer* renderer_ = nullptr;
  Theme theme_;
  std::map<std::string, FontEntry> fonts_;
  std::map<std::string, TextEntry> textCache_;
  std::map<std::string, ImageEntry> imageCache_;
};

}  // namespace fb
