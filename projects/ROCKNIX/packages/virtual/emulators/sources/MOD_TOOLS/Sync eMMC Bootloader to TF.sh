#!/bin/bash

# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 ROCKNIX (https://github.com/ROCKNIX)
# Copyright (C) 2026 FrabbitOS (https://github.com/Frabbit9031/FrabbitOS)
#
# 将设备内置存储（eMMC）上的原厂 bootloader 和引导资源同步到 TF 卡的 /flash 分区。
# 自动识别 eMMC 上的原厂固件分区（支持常见原厂布局），同时保留 FrabbitOS 选定的 DTB。
# 使用 --dry-run 可只检查磁盘并列出资源，不实际写入。

set -euo pipefail

SECTOR_SIZE=512
IDBLOADER_SKIP=64
IDBLOADER_COUNT=16320
FIT_SEEK=16384
FIT_COUNT=8192
BOOTLOADER_COUNT=$((FIT_SEEK + FIT_COUNT - IDBLOADER_SKIP))

log()  { echo "$*"; }
die()  { log "错误: $*"; exit 1; }

require_root() {
  [[ "$(id -u)" -eq 0 ]] || die "需要 root 权限（sudo）。"
}

mmc_type() {
  local dev="$1"
  local base="${dev#/dev/}"
  cat "/sys/block/${base}/device/type" 2>/dev/null || true
}

partition_disk() {
  local part="$1"
  local base="${part#/dev/}"

  if [[ "${base}" =~ ^(mmcblk[0-9]+)p[0-9]+$ ]]; then
    echo "/dev/${BASH_REMATCH[1]}"
    return 0
  fi

  if [[ "${base}" =~ ^(mmcblk[0-9]+)$ ]]; then
    echo "/dev/${base}"
    return 0
  fi

  return 1
}

# 识别 eMMC 上常见的原厂固件分区标签
original_system_name() {
  case "$1" in
    EMUELEC) echo EmuELEC ;;
    AISROCK|aisos) echo "原厂固件" ;;
    *) return 1 ;;
  esac
}

find_original_partition() {
  local emmc_disk="$1"
  local part label

  for part in "${emmc_disk}"p*; do
    [[ -b "${part}" ]] || continue
    label="$(blkid -s LABEL -o value "${part}" 2>/dev/null || true)"
    if original_system_name "${label}" >/dev/null; then echo "${part}"; return 0; fi
  done

  return 1
}

first_partition_sector() {
  local disk="${1#/dev/}" start_file start first=0
  for start_file in /sys/class/block/"${disk}"p*/start; do
    [[ -r "${start_file}" ]] || continue
    start="$(cat "${start_file}")"
    if (( first == 0 || start < first )); then first=${start}; fi
  done
  (( first > 0 )) || return 1
  echo "${first}"
}

validate_tf_layout() {
  local first="$1"
  [[ "${first}" =~ ^[0-9]+$ ]] || die "TF 分区起始位置无效。"
  (( first >= FIT_SEEK + FIT_COUNT )) || die "TF 分区与 bootloader 写入范围重叠。"
}

validate_original_layout() {
  [[ "$1" = aisos && "$2" = "${FIT_SEEK}" &&
     "$3" = "${FIT_COUNT}" && "$4" = uboot ]] || die "不支持的原厂 U-Boot 分区布局。"
}

selected_dtbs() {
  awk 'toupper($1)=="FDT" {sub(/^\//, "", $2); print $2}' "$1"
}

sync_assets() {
  local source="$1" target="$2" backup="$3" dry_run="$4"
  local src rel selected protected manifest copied=0
  manifest="$(mktemp "${WORK:-/tmp}/boot-assets.XXXXXXXX")"
  find "${source}" -type f \( -iname '*.dtb' -o -iname '*.bmp' -o -iname '*.png' \) -print0 >"${manifest}"
  while IFS= read -r -d '' src; do
    rel="${src#"${source}/"}"
    protected=no
    for selected in "${SELECTED_DTBS[@]}"; do
      if [[ "${rel,,}" = "${selected,,}" ]]; then protected=yes; break; fi
    done
    if [[ "${protected}" = yes ]]; then
      log "保留选定 DTB: ${rel}"
      continue
    fi
    log "复制 ${rel} -> ${target}/${rel}"
    if [[ "${dry_run}" = no ]]; then
      if [[ -f "${target}/${rel}" ]]; then
        mkdir -p "${backup}/$(dirname "${rel}")"
        cp -f "${target}/${rel}" "${backup}/${rel}"
      fi
      mkdir -p "${target}/$(dirname "${rel}")"
      cp -f "${src}" "${target}/${rel}.sync-bootloader.tmp"
      mv -f "${target}/${rel}.sync-bootloader.tmp" "${target}/${rel}"
    fi
    copied=$((copied + 1))
  done < "${manifest}"
  rm -f "${manifest}"
  log "引导资源: ${copied} 个文件。"
}

read_bootloader() {
  dd if="$1" of="$2" bs=${SECTOR_SIZE} skip=${IDBLOADER_SKIP} \
    count=${BOOTLOADER_COUNT} status=none
  [[ "$(wc -c < "$2")" -eq $((BOOTLOADER_COUNT * SECTOR_SIZE)) ]] || die "bootloader 读取不完整。"
}

write_bootloader() {
  local image="$1" disk="$2" expected actual
  [[ "$(wc -c < "${image}")" -eq $((BOOTLOADER_COUNT * SECTOR_SIZE)) ]] || die "bootloader 文件大小无效。"
  expected="$(sha256sum "${image}" | awk '{print $1}')"
  dd if="${image}" of="${disk}" bs=${SECTOR_SIZE} seek=${IDBLOADER_SKIP} \
    count=${BOOTLOADER_COUNT} conv=fsync,notrunc status=none
  actual="$(dd if="${disk}" bs=${SECTOR_SIZE} skip=${IDBLOADER_SKIP} \
    count=${BOOTLOADER_COUNT} status=none | sha256sum | awk '{print $1}')"
  [[ "${actual}" = "${expected}" ]] || die "TF bootloader 回读校验失败；备份已保存到 ${BACKUP_DIR}。"
  log "TF bootloader 校验通过 SHA256: ${actual}"
}

cleanup() {
  if [[ "${FLASH_REMOUNTED:-no}" = yes ]]; then mount -o remount,ro /flash || true; fi
  if [[ "${ORIG_MOUNTED:-no}" = yes ]]; then
    umount "${WORK}/original" || return
  fi
  [[ -z "${WORK:-}" ]] || rm -rf "${WORK}"
}

main() {
  local dry_run=no dev label original_name first
  local -a original_dtbs
  case "${1:-}" in
    --dry-run) dry_run=yes ;;
    --help|-h) echo "用法: $0 [--dry-run]"; return ;;
    '') ;;
    *) die "未知参数: $1" ;;
  esac
  (( $# <= 1 )) || die "参数过多。"
  require_root
  if ! tr '\0' ' ' < /proc/device-tree/compatible 2>/dev/null | grep -q 'rockchip,rk3562'; then
    die "此工具仅适用于 RK3562 设备。"
  fi

  FLASH_PART="$(awk '$2=="/flash"{print $1; exit}' /proc/mounts)"
  [[ -n "${FLASH_PART}" && -b "${FLASH_PART}" ]] || die "/flash 未挂载或不是块设备。"
  TF_DISK="$(partition_disk "${FLASH_PART}")" || die "无法确定 TF 卡磁盘。"
  [[ "$(mmc_type "${TF_DISK}")" = SD ]] || die "${TF_DISK} 不是 SD 卡。"
  EMMC_DISK=""
  for dev in /dev/mmcblk*; do
    [[ -b "${dev}" ]] || continue
    [[ "${dev}" =~ p[0-9]+$ ]] && continue
    if [[ "$(mmc_type "${dev}")" = MMC ]]; then EMMC_DISK="${dev}"; break; fi
  done
  [[ -n "${EMMC_DISK}" && "${EMMC_DISK}" != "${TF_DISK}" ]] || die "未找到独立的内置 eMMC。"
  for dev in "${TF_DISK}" "${EMMC_DISK}"; do
    [[ "$(blockdev --getss "${dev}")" = "${SECTOR_SIZE}" ]] || die "${dev} 扇区大小不是 512 字节。"
  done
  first="$(first_partition_sector "${TF_DISK}")" || die "无法读取 TF 分区起始位置。"
  validate_tf_layout "${first}"

  ORIG_PART="$(find_original_partition "${EMMC_DISK}" || true)"
  [[ -n "${ORIG_PART}" ]] || die "eMMC 上未找到原厂固件分区。"
  label="$(blkid -s LABEL -o value "${ORIG_PART}")"
  original_name="$(original_system_name "${label}")"
  if [[ "${label}" = AISROCK ]]; then
    validate_original_layout "$(blkid -s PARTLABEL -o value "${ORIG_PART}")" \
      "$(cat "/sys/class/block/${EMMC_DISK#/dev/}p1/start")" \
      "$(cat "/sys/class/block/${EMMC_DISK#/dev/}p1/size")" \
      "$(blkid -s PARTLABEL -o value "${EMMC_DISK}p1")"
  fi

  log "=== FrabbitOS: 从 eMMC 同步原厂 Bootloader ==="
  log "TF 卡: ${TF_DISK}; /flash: ${FLASH_PART}; 首分区: ${first}"
  log "eMMC: ${EMMC_DISK}; 原厂分区: ${ORIG_PART} (LABEL=${label})"
  log "写入范围: 扇区 ${IDBLOADER_SKIP}..$((FIT_SEEK + FIT_COUNT - 1))"
  WORK="$(mktemp -d)"
  ORIG_MOUNTED=no
  FLASH_REMOUNTED=no
  trap cleanup EXIT
  mkdir "${WORK}/original"
  mount -o ro "${ORIG_PART}" "${WORK}/original"
  ORIG_MOUNTED=yes

  SELECTED_DTBS=()
  if [[ -f /flash/extlinux/extlinux.conf ]]; then
    mapfile -t SELECTED_DTBS < <(selected_dtbs /flash/extlinux/extlinux.conf)
  fi
  if [[ "${label}" = AISROCK ]]; then
    (( ${#SELECTED_DTBS[@]} > 0 )) || die "原厂同步需要 extlinux FDT 条目。"
    [[ -s "${WORK}/original/extlinux/extlinux.conf" ]] || die "原厂 extlinux 配置缺失。"
    mapfile -t original_dtbs < <(selected_dtbs "${WORK}/original/extlinux/extlinux.conf")
    (( ${#original_dtbs[@]} > 0 )) || die "原厂 extlinux 无 FDT 条目。"
    for selected in "${original_dtbs[@]}"; do
      [[ -s "${WORK}/original/${selected}" ]] || die "原厂 DTB 缺失: ${selected}"
    done
  fi
  for selected in "${SELECTED_DTBS[@]}"; do
    [[ -s "/flash/${selected}" ]] || die "选定 DTB 缺失: ${selected}"
    log "保留 extlinux FDT: ${selected}"
  done

  read_bootloader "${EMMC_DISK}" "${WORK}/original-bootloader.bin"
  log "原厂 bootloader SHA256: $(sha256sum "${WORK}/original-bootloader.bin" | awk '{print $1}')"
  if [[ "${dry_run}" = yes ]]; then
    sync_assets "${WORK}/original" /flash "" yes
    log "试运行完成；未写入任何数据。"
    return
  fi

  BACKUP_DIR="$(mktemp -d /storage/.config/bootloader-sync.XXXXXXXX)"
  read_bootloader "${TF_DISK}" "${BACKUP_DIR}/tf-bootloader.bin"
  log "TF 备份: ${BACKUP_DIR} (从扇区 ${IDBLOADER_SKIP} 开始)"
  printf 'TF_DISK=%s\nFLASH_PART=%s\nEMMC_DISK=%s\nORIG_PART=%s\nSECTOR_SIZE=%s\nSTART=%s\nCOUNT=%s\n' \
    "${TF_DISK}" "${FLASH_PART}" "${EMMC_DISK}" "${ORIG_PART}" \
    "${SECTOR_SIZE}" "${IDBLOADER_SKIP}" "${BOOTLOADER_COUNT}" >"${BACKUP_DIR}/layout.txt"
  sha256sum "${BACKUP_DIR}/tf-bootloader.bin" >"${BACKUP_DIR}/SHA256SUMS"

  if awk '$2=="/flash"{print $4}' /proc/mounts | grep -Eq '(^|,)ro(,|$)'; then
    mount -o remount,rw /flash || die "无法以读写方式重新挂载 /flash。"
    FLASH_REMOUNTED=yes
  fi
  sync_assets "${WORK}/original" /flash "${BACKUP_DIR}/assets" no
  sync
  write_bootloader "${WORK}/original-bootloader.bin" "${TF_DISK}"
  sync
  log "完成。请完全关机后再冷启动测试。"
}

if [[ "${BASH_SOURCE[0]}" = "$0" ]]; then main "$@"; fi
