// SPDX-License-Identifier: GPL-3.0-or-later
#include "render.h"

#include <algorithm>
#include <cmath>
#include <cstdio>

#include <SDL_image.h>
#include <SDL_ttf.h>

#include "util.h"

namespace fb {
namespace {

std::string colorKey(Color c) {
  return std::to_string(c.r) + "," + std::to_string(c.g) + "," + std::to_string(c.b) + "," +
         std::to_string(c.a);
}

// Horizontal span [left, right] of a rounded rectangle at row y.
void roundedSpan(int x, int y, int w, int h, int r, int row, int* left, int* right) {
  if (r <= 0) {
    *left = x;
    *right = x + w;
    return;
  }
  if (row < 0) row = 0;
  if (row >= h) row = h - 1;
  int inset = 0;
  if (row < r) {
    double dy = r - row - 0.5;
    double v = static_cast<double>(r) * r - dy * dy;
    inset = r - static_cast<int>(std::sqrt(std::max(0.0, v)));
  } else if (row >= h - r) {
    double dy = row - (h - r) + 0.5;
    double v = static_cast<double>(r) * r - dy * dy;
    inset = r - static_cast<int>(std::sqrt(std::max(0.0, v)));
  }
  *left = x + inset;
  *right = x + w - inset;
}

}  // namespace

Renderer::~Renderer() {
  clearTextCache();
  for (auto& entry : imageCache_) {
    if (entry.second.texture) SDL_DestroyTexture(entry.second.texture);
  }
  imageCache_.clear();
  for (auto& entry : fonts_) {
    if (entry.second.font) TTF_CloseFont(static_cast<TTF_Font*>(entry.second.font));
  }
  fonts_.clear();
}

bool Renderer::init(SDL_Renderer* renderer) {
  renderer_ = renderer;
  if (!renderer_) return false;
  if (TTF_Init() != 0) return false;
  SDL_SetRenderDrawBlendMode(renderer_, SDL_BLENDMODE_BLEND);
  return true;
}

void Renderer::applyTheme(const Theme& theme) {
  theme_ = theme;
  clearTextCache();
  for (auto& entry : fonts_) {
    if (entry.second.font) TTF_CloseFont(static_cast<TTF_Font*>(entry.second.font));
  }
  fonts_.clear();
}

std::string Renderer::resolveFont(bool bold) const {
  std::vector<std::string> candidates;
  if (bold && !theme_.fontBold.empty()) candidates.push_back(theme_.fontBold);
  if (!theme_.fontRegular.empty()) candidates.push_back(theme_.fontRegular);
  candidates.push_back("/usr/share/frabbitos-frontend/fonts/FrabbitSans.ttf");
  candidates.push_back("/usr/share/frabbitos-frontend/fonts/FrabbitSans.otf");
  candidates.push_back("/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed.ttf");
  candidates.push_back("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf");
  for (const auto& c : candidates) {
    if (fileExists(c)) return c;
  }
  return std::string();
}

void* Renderer::fontFor(int size, bool bold) {
  if (size < 6) size = 6;
  std::string key = std::to_string(size) + (bold ? "b" : "r");
  auto it = fonts_.find(key);
  if (it != fonts_.end()) return it->second.font;

  std::string path = resolveFont(bold);
  if (path.empty()) return nullptr;
  TTF_Font* font = TTF_OpenFont(path.c_str(), size);
  if (!font) return nullptr;
  fonts_[key].font = font;
  return font;
}

void Renderer::clearTextCache() {
  for (auto& entry : textCache_) {
    if (entry.second.texture) SDL_DestroyTexture(entry.second.texture);
  }
  textCache_.clear();
}

void Renderer::clear(Color color) {
  SDL_SetRenderDrawColor(renderer_, color.r, color.g, color.b, color.a);
  SDL_RenderClear(renderer_);
}

void Renderer::present() {
  if (renderer_) SDL_RenderPresent(renderer_);
}

void Renderer::fillRect(const SDL_Rect& r, Color color) {
  SDL_SetRenderDrawColor(renderer_, color.r, color.g, color.b, color.a);
  SDL_RenderFillRect(renderer_, &r);
}

void Renderer::fillRoundRect(const SDL_Rect& r, int radius, Color color) {
  if (r.w <= 0 || r.h <= 0) return;
  int rad = std::min(radius, std::min(r.w, r.h) / 2);
  if (rad <= 1) {
    fillRect(r, color);
    return;
  }
  SDL_SetRenderDrawColor(renderer_, color.r, color.g, color.b, color.a);
  for (int row = 0; row < r.h; ++row) {
    int left = 0, right = 0;
    roundedSpan(r.x, r.y, r.w, r.h, rad, row, &left, &right);
    SDL_Rect line{left, r.y + row, right - left, 1};
    SDL_RenderFillRect(renderer_, &line);
  }
}

void Renderer::strokeRoundRect(const SDL_Rect& r, int radius, Color color, int thickness) {
  if (r.w <= 0 || r.h <= 0 || thickness <= 0) return;
  int rad = std::min(radius, std::min(r.w, r.h) / 2);
  int innerRad = std::max(0, rad - thickness);
  SDL_Rect inner{r.x + thickness, r.y + thickness, r.w - thickness * 2, r.h - thickness * 2};
  if (inner.w <= 0 || inner.h <= 0) return;

  SDL_SetRenderDrawColor(renderer_, color.r, color.g, color.b, color.a);
  for (int row = 0; row < r.h; ++row) {
    int outL = 0, outR = 0;
    roundedSpan(r.x, r.y, r.w, r.h, rad, row, &outL, &outR);
    int inL = outL, inR = outR;
    int iy = row - thickness;
    if (iy >= 0 && iy < inner.h) {
      roundedSpan(inner.x, inner.y, inner.w, inner.h, innerRad, iy, &inL, &inR);
    }
    if (iy < 0 || iy >= inner.h) {
      SDL_Rect line{outL, r.y + row, outR - outL, 1};
      SDL_RenderFillRect(renderer_, &line);
      continue;
    }
    SDL_Rect leftStrip{outL, r.y + row, inL - outL, 1};
    SDL_Rect rightStrip{inR, r.y + row, outR - inR, 1};
    if (leftStrip.w > 0) SDL_RenderFillRect(renderer_, &leftStrip);
    if (rightStrip.w > 0) SDL_RenderFillRect(renderer_, &rightStrip);
  }
}

void Renderer::text(const std::string& value, int x, int y, Color color, int size, bool bold,
                    TextAlign align) {
  if (value.empty()) return;
  TTF_Font* font = static_cast<TTF_Font*>(fontFor(size, bold));
  if (!font) return;

  std::string key = std::to_string(size) + (bold ? "b" : "r") + colorKey(color) + "|" + value;
  auto it = textCache_.find(key);
  if (it == textCache_.end()) {
    SDL_Color fg{color.r, color.g, color.b, color.a};
    SDL_Surface* surface = TTF_RenderUTF8_Blended(font, value.c_str(), fg);
    if (!surface) return;
    TextEntry entry;
    entry.texture = SDL_CreateTextureFromSurface(renderer_, surface);
    entry.w = surface->w;
    entry.h = surface->h;
    SDL_FreeSurface(surface);
    if (!entry.texture) return;
    SDL_SetTextureBlendMode(entry.texture, SDL_BLENDMODE_BLEND);
    it = textCache_.emplace(key, entry).first;
  }

  int drawX = x;
  if (align == AlignCenter) drawX = x - it->second.w / 2;
  else if (align == AlignRight) drawX = x - it->second.w;
  SDL_Rect dst{drawX, y, it->second.w, it->second.h};
  SDL_RenderCopy(renderer_, it->second.texture, nullptr, &dst);
}

int Renderer::textWidth(const std::string& value, int size, bool bold) {
  TTF_Font* font = static_cast<TTF_Font*>(fontFor(size, bold));
  if (!font || value.empty()) return 0;
  int w = 0, h = 0;
  if (TTF_SizeUTF8(font, value.c_str(), &w, &h) != 0) return 0;
  return w;
}

int Renderer::lineHeight(int size) {
  TTF_Font* font = static_cast<TTF_Font*>(fontFor(size, false));
  if (!font) return size;
  return TTF_FontHeight(font);
}

void Renderer::image(const std::string& path, const SDL_Rect& dst, int radius, bool cover) {
  if (path.empty()) return;
  auto it = imageCache_.find(path);
  if (it == imageCache_.end()) {
    ImageEntry entry;
    SDL_Texture* texture = IMG_LoadTexture(renderer_, path.c_str());
    if (!texture) {
      entry.failed = true;
    } else {
      entry.texture = texture;
      SDL_SetTextureBlendMode(texture, SDL_BLENDMODE_BLEND);
      int w = 0, h = 0;
      SDL_QueryTexture(texture, nullptr, nullptr, &w, &h);
      entry.w = w;
      entry.h = h;
    }
    it = imageCache_.emplace(path, entry).first;
  }
  ImageEntry& entry = it->second;
  if (!entry.texture || entry.w <= 0 || entry.h <= 0) return;

  SDL_Rect src{0, 0, entry.w, entry.h};
  SDL_Rect out = dst;
  if (cover) {
    double srcRatio = static_cast<double>(entry.w) / entry.h;
    double dstRatio = static_cast<double>(dst.w) / dst.h;
    if (srcRatio > dstRatio) {
      int newW = static_cast<int>(entry.h * dstRatio);
      src.x = (entry.w - newW) / 2;
      src.w = newW;
    } else {
      int newH = static_cast<int>(entry.w / dstRatio);
      src.y = (entry.h - newH) / 2;
      src.h = newH;
    }
  } else {
    double scale = std::min(static_cast<double>(dst.w) / entry.w,
                            static_cast<double>(dst.h) / entry.h);
    int w = static_cast<int>(entry.w * scale);
    int h = static_cast<int>(entry.h * scale);
    out.x = dst.x + (dst.w - w) / 2;
    out.y = dst.y + (dst.h - h) / 2;
    out.w = w;
    out.h = h;
  }
  SDL_RenderCopy(renderer_, entry.texture, &src, &out);

  if (radius > 0) {
    // soften corners with thin surface-colored arcs is overkill; keep square art.
  }
}

void Renderer::gradientRect(const SDL_Rect& r, Color top, Color bottom) {
  if (r.h <= 0) return;
  for (int row = 0; row < r.h; ++row) {
    double t = static_cast<double>(row) / std::max(1, r.h - 1);
    Color c(static_cast<int>(top.r + (bottom.r - top.r) * t),
            static_cast<int>(top.g + (bottom.g - top.g) * t),
            static_cast<int>(top.b + (bottom.b - top.b) * t), 255);
    SDL_Rect line{r.x, r.y + row, r.w, 1};
    fillRect(line, c);
  }
}

}  // namespace fb
