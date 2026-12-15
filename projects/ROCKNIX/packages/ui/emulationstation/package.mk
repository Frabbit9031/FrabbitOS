# SPDX-License-Identifier: GPL-2.0
# Copyright (C) 2024-present ROCKNIX (https://github.com/ROCKNIX)

PKG_NAME="emulationstation"
PKG_VERSION="master"
PKG_LICENSE="GPL"
PKG_SITE="https://github.com/AveyondFly/emulationstation-next"
PKG_URL="${PKG_SITE}.git"
PKG_DEPENDS_TARGET="boost toolchain SDL2 freetype curl freeimage bash rapidjson SDL2_mixer fping p7zip alsa vlc drm_tool pugixml"
PKG_NEED_UNPACK="busybox"
PKG_LONGDESC="Emulationstation emulator frontend"
PKG_BUILD_FLAGS="-gold"
GET_HANDLER_SUPPORT="git"
PKG_PATCH_DIRS+="${DEVICE}"

if [ ! "${OPENGL}" = "no" ]; then
  PKG_DEPENDS_TARGET+=" ${OPENGL} glu"
  PKG_CMAKE_OPTS_TARGET+=" -DGL=1"
fi

if [ ! "${OPENGLES_SUPPORT}" = no ]; then
  PKG_DEPENDS_TARGET+=" ${OPENGLES}"
  PKG_CMAKE_OPTS_TARGET+=" -DGLES2=1"
fi

PKG_CMAKE_OPTS_TARGET+=" -DROCKNIX=1 \
                         -DDISABLE_KODI=1 \
                         -DENABLE_FILEMANAGER=0 \
                         -DCEC=0 \
                         -DENABLE_PULSE=1 \
                         -DUSE_SYSTEM_PUGIXML=1"

post_unpack() {
  # FrabbitOS branding: use sed instead of patch to tolerate upstream code drift
  find ${PKG_BUILD}/es-app/src ${PKG_BUILD}/es-core/src -type f \( -name "*.cpp" -o -name "*.h" \) 2>/dev/null | while read f; do
    sed -i 's/"ROCKNIX"/"FrabbitOS"/g; s/"rocknix"/"frabbitos"/g' "$f" 2>/dev/null || true
    # Branding that lives inside longer display strings (dialogs, warnings, version banner)
    sed -i 's/IF YOU PAID FOR ROCKNIX/IF YOU PAID FOR FrabbitOS/g' "$f" 2>/dev/null || true
    sed -i 's/ROCKNIX IS FREE SOFTWARE/FrabbitOS IS FREE SOFTWARE/g' "$f" 2>/dev/null || true
    sed -i 's/ROCKNIX partition/FrabbitOS partition/g' "$f" 2>/dev/null || true
    sed -i 's/ROCKNIX_BACKUP/FRABBITOS_BACKUP/g' "$f" 2>/dev/null || true
    sed -i 's/AURKNIX-Emulationstation/FrabbitOS-Emulationstation/g' "$f" 2>/dev/null || true
    sed -i 's/ROCKNIX-Emulationstation/FrabbitOS-Emulationstation/g' "$f" 2>/dev/null || true
    sed -i 's/"AURKNIX/"FrabbitOS/g; s/"AURKNIX /"FrabbitOS /g' "$f" 2>/dev/null || true
    sed -i 's/ENABLE ROCKNIX SCREENSHOT/ENABLE FrabbitOS SCREENSHOT/g' "$f" 2>/dev/null || true
    sed -i 's/BATOCERA SPLASH IMAGE/FrabbitOS SPLASH IMAGE/g' "$f" 2>/dev/null || true
  done

  # Locale catalogs carry the same brand strings (they are shipped as .po files)
  find ${PKG_BUILD}/locale -type f -name "*.po" 2>/dev/null | while read f; do
    sed -i 's/ROCKNIX/FrabbitOS/g; s/AURKNIX/FrabbitOS/g' "$f" 2>/dev/null || true
  done
}

pre_configure_target() {
  for key in SCREENSCRAPER_DEV_LOGIN \
        GAMESDB_APIKEY \
        CHEEVOS_DEV_LOGIN
  do
    if [ -z "${!key}" ]
    then
      echo "WARNING: ${key} not declared, will not build support."
    else
      echo "USING: ${key} = ${!key}"
    fi
  done

  export DEVICE=$(echo ${DEVICE^^} | sed "s#-#_##g")
}

makeinstall_target() {
  mkdir -p ${INSTALL}/usr/config/locale
  cp -rf ${PKG_BUILD}/locale/lang/* ${INSTALL}/usr/config/locale/

  # Pre-generate default (en_US.UTF-8) locale for lower-end devices to speed up first boot
  # This saves a minute or two on RK3326 in a cost of about 1 MB of SYSTEM size
  # Copy-paste of a locale generating part of es_settings script
  I18NPATH=$(get_install_dir glibc)/usr/share/i18n/locales/ \
    localedef --force --verbose --inputfile=en_US --charmap=UTF-8 \
    ${INSTALL}/usr/config/locale/en_US.UTF-8 || true

  mkdir -p ${INSTALL}/usr/config/emulationstation/resources
  cp -rf ${PKG_BUILD}/resources/* ${INSTALL}/usr/config/emulationstation/resources/
  rm -rf ${INSTALL}/usr/config/emulationstation/resources/logo.png

  mkdir -p ${INSTALL}/usr/bin
  cp ${PKG_BUILD}/es_settings ${INSTALL}/usr/bin
  chmod 0755 ${INSTALL}/usr/bin/es_settings

  cp ${PKG_BUILD}/start_es.sh ${INSTALL}/usr/bin
  chmod 0755 ${INSTALL}/usr/bin/start_es.sh

  cp ${PKG_BUILD}/serial_number_check ${INSTALL}/usr/bin
  chmod 0755 ${INSTALL}/usr/bin/serial_number_check

  mkdir -p ${INSTALL}/usr/bin
  #ln -sf /storage/.config/emulationstation/resources ${INSTALL}/usr/bin/resources
  cp -rf ${PKG_BUILD}/emulationstation ${INSTALL}/usr/bin

  mkdir -p ${INSTALL}/etc/emulationstation/
  ln -sf /storage/.config/emulationstation/themes ${INSTALL}/etc/emulationstation/

  cp -rf ${PKG_DIR}/config/common/*.cfg ${INSTALL}/usr/config/emulationstation

  # Enable navigation sounds by default
  sed -i 's|</config>|  <bool name="EnableSounds" value="true" />\n</config>|' \
    ${INSTALL}/usr/config/emulationstation/es_settings.cfg

  # Add device-specific settings for S905
  if [ "${DEVICE}" = "S905" ]; then
    sed -i 's|</config>|  <bool name="BackgroundJoystickInput" value="true" />\n</config>|' \
      ${INSTALL}/usr/config/emulationstation/es_settings.cfg
  fi

  # If we're not an emulation device, ES may still be installed so we need a default config.
  if [ "${EMULATION_DEVICE}" = "no" ] || \
     [ "${BASE_ONLY}" = "true" ]
  then
    cat <<EOF >${INSTALL}/usr/config/emulationstation/es_systems.cfg
<?xml version="1.0" encoding="UTF-8"?>
<systemList>
        <system>
                <name>tools</name>
                <fullname>Tools</fullname>
                <manufacturer>FrabbitOS</manufacturer>
                <release>2024</release>
                <hardware>system</hardware>
                <path>/storage/.config/modules</path>
                <extension>.sh</extension>
                <command>%ROM%</command>
                <platform>tools</platform>
                <theme>tools</theme>
        </system>
</systemList>
EOF
  fi

  ln -sf ${INSTALL}/usr/config/emulationstation/es_systems.cfg ${INSTALL}/etc/emulationstation/es_systems.cfg

  ln -sf /storage/.cache/system_timezone ${INSTALL}/etc/timezone

  #Delete all vulkan options from es_features when vulkan is not present
  if [ ! "${VULKAN_SUPPORT}" = "yes" ]
    then
      sed -i '/vulkan/d' ${INSTALL}/usr/config/emulationstation/es_features.cfg
  fi
}


post_install() {
  mkdir -p ${INSTALL}/usr/share
  ln -sf /storage/.config/locale ${INSTALL}/usr/share/locale

  mkdir -p ${INSTALL}/usr/lib
  ln -sf /usr/share/locale ${INSTALL}/usr/lib/locale

  ln -sf /usr/share/locale  ${INSTALL}/usr/config/emulationstation/locale
}
