# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026-present FrabbitOS

PKG_NAME="frabbitos-frontend"
PKG_VERSION="0.1.0"
PKG_LICENSE="GPL-3.0-or-later"
PKG_SITE="https://github.com/Frabbit9031/FrabbitOS"
PKG_URL=""
PKG_DEPENDS_TARGET="toolchain SDL2 SDL2_image SDL2_ttf dejavu"
PKG_LONGDESC="FrabbitOS native frontend (SDL2) with swappable theme packs"
PKG_TOOLCHAIN="cmake"

PKG_CMAKE_OPTS_TARGET="-DCMAKE_BUILD_TYPE=Release"
