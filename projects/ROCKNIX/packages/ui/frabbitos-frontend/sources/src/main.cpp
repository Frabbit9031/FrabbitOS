// SPDX-License-Identifier: GPL-3.0-or-later
#include <cstdio>
#include <vector>

#include <SDL.h>

#include "app.h"

namespace {

std::vector<SDL_GameController*> g_controllers;

void openController(int deviceIndex) {
  if (!SDL_IsGameController(deviceIndex)) return;
  SDL_GameController* controller = SDL_GameControllerOpen(deviceIndex);
  if (controller) g_controllers.push_back(controller);
}

void closeController(SDL_JoystickID instanceId) {
  for (auto it = g_controllers.begin(); it != g_controllers.end(); ++it) {
    SDL_Joystick* joystick = SDL_GameControllerGetJoystick(*it);
    if (joystick && SDL_JoystickInstanceID(joystick) == instanceId) {
      SDL_GameControllerClose(*it);
      g_controllers.erase(it);
      return;
    }
  }
}

}  // namespace

int main(int argc, char** argv) {
  (void)argc;
  (void)argv;

  SDL_SetHint(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, "1");
  SDL_SetHint(SDL_HINT_VIDEO_WAYLAND_ALLOW_LIBDECOR, "0");
  // Reuse the existing sway window rules (output focus, dual screen handling)
  // that ROCKNIX ships for the UI.
  SDL_SetHint(SDL_HINT_APP_NAME, "emulationstation");

  if (SDL_Init(SDL_INIT_VIDEO | SDL_INIT_GAMECONTROLLER | SDL_INIT_EVENTS) != 0) {
    fprintf(stderr, "SDL_Init failed: %s\n", SDL_GetError());
    return 1;
  }

  SDL_ShowCursor(SDL_DISABLE);

  SDL_Window* window = SDL_CreateWindow("FrabbitOS", SDL_WINDOWPOS_UNDEFINED,
                                        SDL_WINDOWPOS_UNDEFINED, 1024, 768,
                                        SDL_WINDOW_FULLSCREEN_DESKTOP | SDL_WINDOW_SHOWN);
  if (!window) {
    fprintf(stderr, "SDL_CreateWindow failed: %s\n", SDL_GetError());
    SDL_Quit();
    return 1;
  }

  SDL_Renderer* renderer = SDL_CreateRenderer(
      window, -1, SDL_RENDERER_ACCELERATED | SDL_RENDERER_PRESENTVSYNC);
  if (!renderer) {
    renderer = SDL_CreateRenderer(window, -1, SDL_RENDERER_ACCELERATED);
  }
  if (!renderer) {
    renderer = SDL_CreateRenderer(window, -1, SDL_RENDERER_SOFTWARE);
  }
  if (!renderer) {
    fprintf(stderr, "SDL_CreateRenderer failed: %s\n", SDL_GetError());
    SDL_DestroyWindow(window);
    SDL_Quit();
    return 1;
  }

  int width = 1024;
  int height = 768;
  SDL_GetRendererOutputSize(renderer, &width, &height);

  for (int i = 0; i < SDL_NumJoysticks(); ++i) openController(i);

  int exitCode = 0;
  {
    fb::App app;
    if (!app.init(renderer, width, height)) {
      fprintf(stderr, "frontend init failed\n");
      exitCode = 1;
    } else {
      Uint32 last = SDL_GetTicks();
      while (!app.quitRequested()) {
        SDL_Event event;
        while (SDL_PollEvent(&event)) {
          if (event.type == SDL_CONTROLLERDEVICEADDED) {
            openController(event.cdevice.which);
          } else if (event.type == SDL_CONTROLLERDEVICEREMOVED) {
            closeController(event.cdevice.which);
          } else {
            app.handleEvent(event);
          }
        }

        Uint32 now = SDL_GetTicks();
        app.update(now - last);
        last = now;

        app.render();
        if (!(SDL_GetWindowFlags(window) & SDL_WINDOW_INPUT_FOCUS)) {
          SDL_Delay(30);
        }
      }
    }
  }

  for (auto* controller : g_controllers) SDL_GameControllerClose(controller);
  g_controllers.clear();

  SDL_DestroyRenderer(renderer);
  SDL_DestroyWindow(window);
  SDL_Quit();
  return exitCode;
}
