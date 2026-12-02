cmake_minimum_required(VERSION 3.16)
project(frabbitos-frontend CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

find_package(PkgConfig REQUIRED)
pkg_check_modules(SDL2 REQUIRED sdl2)
pkg_check_modules(SDL2_IMAGE REQUIRED SDL2_image)
pkg_check_modules(SDL2_TTF REQUIRED SDL2_ttf)

add_executable(frabbitos-frontend
  src/main.cpp
  src/app.cpp
  src/json.cpp
  src/library.cpp
  src/theme.cpp
  src/render.cpp
  src/launcher.cpp
  src/util.cpp
)

target_include_directories(frabbitos-frontend PRIVATE
  ${SDL2_INCLUDE_DIRS}
  ${SDL2_IMAGE_INCLUDE_DIRS}
  ${SDL2_TTF_INCLUDE_DIRS}
)

target_link_directories(frabbitos-frontend PRIVATE
  ${SDL2_LIBRARY_DIRS}
  ${SDL2_IMAGE_LIBRARY_DIRS}
  ${SDL2_TTF_LIBRARY_DIRS}
)

target_compile_options(frabbitos-frontend PRIVATE
  ${SDL2_CFLAGS_OTHER}
  -Wall
)

# Theme baked into the image. Users cannot change it; a developer-only unlock
# file enables the theme picker for on-device testing.
target_compile_definitions(frabbitos-frontend PRIVATE
  FRABBITS_DEFAULT_THEME="3ds"
  FRABBITS_UNLOCK_TOKEN="FRABBITS-DEV-2026"
)

target_link_libraries(frabbitos-frontend PRIVATE
  ${SDL2_LIBRARIES}
  ${SDL2_IMAGE_LIBRARIES}
  ${SDL2_TTF_LIBRARIES}
  pthread
)

install(TARGETS frabbitos-frontend RUNTIME DESTINATION usr/bin)

install(DIRECTORY themes/ DESTINATION usr/share/frabbitos-frontend/themes)
if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/fonts")
  install(DIRECTORY fonts/ DESTINATION usr/share/frabbitos-frontend/fonts)
endif()
