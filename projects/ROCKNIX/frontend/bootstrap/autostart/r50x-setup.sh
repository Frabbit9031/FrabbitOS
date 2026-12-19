#!/bin/sh
# r50x 前端开机钩子：把 service 部署到 systemd 的 /run 搜索路径并 reload。
# 由 /usr/bin/autostart 在启动 ${UI_SERVICE} 之前调用。
SRC=/storage/.config/r50x-frontend/r50x-frontend.service
DST=/run/systemd/system/r50x-frontend.service
if [ -f "$SRC" ]; then
  cp "$SRC" "$DST"
  /usr/bin/systemctl daemon-reload
fi

# 镜像内只保留『任意门』作为唯一界面：开机先停掉原版 essway（sway+ES）、
# emustation 和 sway，并在本次开机内 mask，防止被其他脚本再次拉起。
# 已在 1.5 实测：Ports 版 3DS（pocket-native）退出时会执行
#   systemctl start sway.service essway.service
#   systemctl start emustation.service
# 未屏蔽时原版界面会和任意门同时抢显示，表现为两个界面来回闪屏。
# 失败不影响启动；回退脚本 fallback_es.sh 会先解除 mask 再启动原版界面。
for unit in essway.service emustation.service sway.service; do
  /usr/bin/systemctl stop "$unit" >/dev/null 2>&1 || true
  /usr/bin/systemctl mask --runtime "$unit" >/dev/null 2>&1 || true
  /usr/bin/systemctl stop "$unit" >/dev/null 2>&1 || true
done

# HDMI 热插拔：原版 handle-hdmi-hotplug 只认 emulationstation，任意门运行时不会动作。
# 这里用独立的轻量监控，插拔电视后重启前端，让 KMSDRM 重新枚举 HDMI/DSI 输出。
if [ -f /storage/.config/tym-hdmi-watch.sh ]; then
  /bin/sh /storage/.config/tym-hdmi-watch.sh >/dev/null 2>&1 &
fi

# 开机授权服务：生成/刷新机器码。镜像内没有预置 enable 链接时也保证启动一次。
if [ -f /usr/lib/systemd/system/tym-device-code.service ]; then
  /usr/bin/systemctl --no-block start tym-device-code.service >/dev/null 2>&1 || true
fi

# r50x 前端需要游戏卡可写（导入游戏 / cheat 同步等）。
# ROCKNIX 默认把外置游戏卡超级块挂为 ro（只读 ROM 库），这里改回 rw。
# 仅当 /storage/roms 已挂载时执行；已是 rw 时 remount 为空操作；失败不影响启动。
if grep -q ' /storage/roms ' /proc/self/mountinfo 2>/dev/null; then
  mount -o remount,rw /storage/roms 2>/dev/null || true
fi

# 应用 /storage/update 内的增量包（前端 / 配置 / roms / ports 白名单）。
# 必须在启动 ${UI_SERVICE} 之前完成；任何失败都不阻止开机。
UPDATER=/storage/.config/r50x-frontend/apply-update.py
if [ -f "$UPDATER" ]; then
  for package in /storage/update/*.zip; do
    [ -e "$package" ] || continue
    timeout 180 /usr/bin/python3 "$UPDATER" >/dev/null 2>&1 || true
    break
  done
fi
