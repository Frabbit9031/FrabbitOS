# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2018-present 5schatten (https://github.com/5schatten)

PKG_NAME="portaudio"
PKG_VERSION="v19.7.0"
PKG_SHA256="5af29ba58bbdbb7bbcefaaecc77ec8fc413f0db6f4c4e286c40c3e1b83174fa0"
PKG_LICENSE="ISC"
PKG_SITE="https://portaudio.com"
PKG_URL="https://github.com/PortAudio/portaudio/archive/refs/tags/${PKG_VERSION}.tar.gz"
PKG_DEPENDS_TARGET="toolchain alsa-lib"
PKG_LONGDESC="PortAudio is a free, cross-platform, open-source, audio I/O library."

PKG_CMAKE_OPTS_TARGET="-DCMAKE_POLICY_VERSION_MINIMUM=3.5"
