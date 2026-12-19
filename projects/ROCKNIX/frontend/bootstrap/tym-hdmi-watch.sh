#!/bin/sh
# HDMI 热插拔监控：任意门是 KMSDRM 直出，插上/拔掉电视后需要重启前端重新枚举输出。
# 由 autostart/r50x-setup.sh 用 sh 启动，不依赖文件执行位。
#
# 除显示切换外，本机还需要处理两件事：
# 1. 音频：rk628 的 HDMI 声卡在驱动层存在，但 WirePlumber 在 HDMI 热插入后不会
#    自动新建对应 sink，导致电视无声。插入时重建音频设备并把默认输出切到 HDMI；
#    拔出时恢复喇叭（Playback Path=SPK）并切回内置声卡。
# 2. 内屏：HDMI 拔出后内核会把 DSI 连接器标成 disconnected，前端即使重启也不会
#    重新点亮内屏，表现为黑屏但有声音。这里强制把 DSI 连接器置回 connected。
# 3. 输出选择：前端用 SDL2 KMSDRM，只绑定第一个 connected 的 connector（内屏
#    DSI-1），所以电视会一直黑屏。接上电视时把 DSI 置 off，桌面才会落到 HDMI；
#    拔掉时再写回 on。
LOG=/storage/.config/tym-hdmi.log
STATUS=/storage/.config/r50x-frontend/data/status.json
READY=/storage/.config/r50x-frontend/data/boot-ready.json
# 兜底手动 sink 的名字（同时会被 hdmi_sink_name 的 /rk628/ 匹配到）
FALLBACK_SINK=rk628_hdmi

[ -f "$LOG" ] || : >"$LOG"

# pactl 依赖 XDG_RUNTIME_DIR，必须和普通会话保持一致。
# 注意：/etc/profile 自带同名 log()，这里必须用独立名字，否则日志会被写到 syslog。
. /etc/profile 2>/dev/null || true

hlog() { echo "$(date '+%F %T') $*" >>"$LOG"; }

DSI_STATUS=$(ls /sys/class/drm/card*-DSI-*/status 2>/dev/null | head -n1)
HDMI_STATUS=$(ls /sys/class/drm/card*-HDMI-A-*/status 2>/dev/null | head -n1)

hdmi_status() {
  state=""
  [ -n "$HDMI_STATUS" ] && state="$(cat "$HDMI_STATUS" 2>/dev/null)"
  [ -n "$state" ] || state="$(cat /run/hdmi-status.last 2>/dev/null)"
  echo "$state"
}

hdmi_sink_name() {
  pactl list short sinks 2>/dev/null | awk '/rk628/ {print $2; exit}'
}

spk_sink_name() {
  pactl list short sinks 2>/dev/null | awk '/rk817/ {print $2; exit}'
}

set_playback_path() {
  amixer -c "${ALSA_PRIMARY_CARD:-0}" -q cset name="Playback Path" "$1" >/dev/null 2>&1 || true
}

move_streams() {
  [ -n "$1" ] || return 0
  for id in $(pactl list short sink-inputs 2>/dev/null | awk '{print $1}'); do
    pactl move-sink-input "$id" "$1" >/dev/null 2>&1 || true
  done
}

# WirePlumber 有时不给 rk628 建 sink（驱动报 Sink do not support audio），
# 但 hw:1,0 本身可用，这种情况手动挂一个 ALSA sink 兜底。
load_fallback_sink() {
  [ -n "$(hdmi_sink_name)" ] && return 0
  hlog "load fallback alsa sink hw:1,0"
  pactl load-module module-alsa-sink device=hw:1,0 rate=48000 channels=2 \
    sink_name="$FALLBACK_SINK" >/dev/null 2>&1 || true
  sleep 1
}

unload_fallback_sink() {
  pactl list short modules 2>/dev/null | awk -v name="sink_name=$FALLBACK_SINK" \
    'index($0, name) {print $1}' | while read -r id; do
    pactl unload-module "$id" >/dev/null 2>&1 || true
  done
}

audio_hdmi() {
  if [ -z "$(hdmi_sink_name)" ]; then
    hlog "hdmi sink missing, restart wireplumber"
    /usr/bin/systemctl restart wireplumber >/dev/null 2>&1 || true
    sleep 3
    load_fallback_sink
  fi
  sink="$(hdmi_sink_name)"
  if [ -n "$sink" ]; then
    pactl set-default-sink "$sink" >/dev/null 2>&1 || true
    move_streams "$sink"
    hlog "audio -> hdmi ($sink)"
  else
    # HDMI 声卡仍不可用：至少别把喇叭留在静音状态。
    set_playback_path SPK
    hlog "hdmi sink still missing, speaker restored"
  fi
}

audio_internal() {
  unload_fallback_sink
  set_playback_path SPK
  sink="$(spk_sink_name)"
  if [ -n "$sink" ]; then
    pactl set-default-sink "$sink" >/dev/null 2>&1 || true
    move_streams "$sink"
  fi
  hlog "audio -> internal"
}

ui_active() { /usr/bin/systemctl is-active --quiet r50x-frontend.service >/dev/null 2>&1; }

game_running() { /usr/bin/pgrep -f 'runemu\.sh' >/dev/null 2>&1; }

# 前端 supervisor 每次开机只允许回退一次，标记写在 /run 里。
# 不删的话后续 start 会立刻以 already_fell_back_this_boot 退出，
# 表现为“画面再也回不来，只能重启整机”。
FALLBACK_MARKER=/run/r50x-frontend-fallback.json

# 当前界面：主前端活着就重启它；否则多半是 supervisor 回退到了 emulationstation，
# 回退 UI 会一直占着 DRM，必须先清掉再拉起，否则重新点亮的 DSI 也画不出来。
restart_ui() {
  if game_running; then
    hlog "game running, skip ui restart"
    return 0
  fi
  if ui_active; then
    /usr/bin/systemctl restart r50x-frontend.service >/dev/null 2>&1
    return 0
  fi
  if [ -f "$FALLBACK_MARKER" ]; then
    hlog "clear fallback marker: $(tr -d '\n' < "$FALLBACK_MARKER" 2>/dev/null | cut -c1-100)"
    rm -f "$FALLBACK_MARKER" 2>/dev/null
  fi
  # 回退 UI 由 systemd 托管，pkill 会被立刻拉起，必须停单元
  /usr/bin/systemctl stop emustation.service >/dev/null 2>&1
  /usr/bin/pkill -f '/usr/bin/emulationstation' >/dev/null 2>&1
  sleep 1
  /usr/bin/systemctl start r50x-frontend.service >/dev/null 2>&1
}

# 单实例：没有 --daemon 时负责把自己放到后台。
if [ "$1" != "--daemon" ]; then
  if pgrep -f 'tym-hdmi-watch\.sh --daemon' >/dev/null 2>&1; then
    exit 0
  fi
  if command -v setsid >/dev/null 2>&1; then
    setsid /bin/sh "$0" --daemon >/dev/null 2>&1 &
  else
    ( trap '' HUP; exec /bin/sh "$0" --daemon ) >/dev/null 2>&1 &
  fi
  exit 0
fi

STATE=""
PENDING=0
PENDING_AT=0
ATTEMPT=0
STABLE_AT=0
LAST_TRY=0
LAST_GUARD=0
LAST_UI=0
UI_FIXES=0
hlog "watch started"

while true; do
  sleep 2
  CURRENT="$(hdmi_status)"
  [ -n "$CURRENT" ] || continue
  NOW="$(date +%s)"

  # 首次读取只记录初始状态；仅当连接器状态与当前 HDMI 状态不一致时才纠正，
  # 避免开机阶段无谓重启前端。
  if [ -z "$STATE" ]; then
    STATE="$CURRENT"
    STABLE_AT="$NOW"
    if [ "$CURRENT" = "connected" ]; then
      want="off"
      audio_hdmi
    else
      want="on"
      audio_internal
    fi
    if [ -n "$DSI_STATUS" ]; then
      cur=$(cat "$DSI_STATUS" 2>/dev/null)
      # 读回来是 connected/disconnected，写入的 on/off 只是强制探测指令，
      # 因此只有状态确实不符时才动作，避免每次启动都白重启一次界面。
      if { [ "$want" = "on" ] && [ "$cur" = "disconnected" ]; } || \
         { [ "$want" = "off" ] && [ "$cur" = "connected" ]; }; then
        echo "$want" > "$DSI_STATUS" 2>/dev/null || true
        hlog "initial display align: dsi=$want"
        PENDING=1
        PENDING_AT="$NOW"
      fi
    fi
    continue
  fi

  if [ "$CURRENT" != "$STATE" ]; then
    hlog "hdmi $STATE -> $CURRENT"
    STATE="$CURRENT"
    PENDING=1
    PENDING_AT="$NOW"
    STABLE_AT="$NOW"
    ATTEMPT=0
    UI_FIXES=0
    continue
  fi

  # 状态持续稳定一段时间后清空重试计数，避免一次抖动把次数用光。
  [ $((NOW - STABLE_AT)) -ge 60 ] && ATTEMPT=0

  # 周期性看护：udev 的 hdmi-speaker 在 HDMI 接通时会把 Playback Path 设成 OFF，
  # 但这条板子未必有 HDMI sink，结果整机静音。这里负责自愈。
  if [ $((NOW - LAST_GUARD)) -ge 15 ]; then
    LAST_GUARD="$NOW"
    if [ "$STATE" = "connected" ] && [ -z "$(hdmi_sink_name)" ]; then
      load_fallback_sink
      sink="$(hdmi_sink_name)"
      if [ -n "$sink" ]; then
        pactl set-default-sink "$sink" >/dev/null 2>&1 || true
        move_streams "$sink"
        hlog "guard: hdmi sink restored ($sink)"
      else
        set_playback_path SPK
      fi
    fi
  fi
  # 内屏自愈：HDMI 没接时 DSI 必须是 on，否则整块内屏是黑的。
  # 内核在 HDMI 插入时会把 DSI 标成 disconnected，拔出后不会自己恢复；
  # 而前端一旦挂掉，下面的状态机又会因为“等前端活着”而不执行，
  # 所以这里独立看护，发现 DSI 不对就拉回并重启界面。
  if [ $((NOW - LAST_UI)) -ge 15 ] && [ "$UI_FIXES" -lt 3 ]; then
    LAST_UI="$NOW"
    if [ "$STATE" != "connected" ] && [ -n "$DSI_STATUS" ]; then
      dsi_now=$(cat "$DSI_STATUS" 2>/dev/null)
      # 读回来的是真实状态(connected/disconnected)，写入的 on/off 是强制探测指令，
      # 所以这里只在“确实断开”时纠正，避免反复重启界面。
      if [ "$dsi_now" = "disconnected" ]; then
        echo on > "$DSI_STATUS" 2>/dev/null || true
        UI_FIXES=$((UI_FIXES + 1))
        hlog "watchdog: dsi=$dsi_now -> on, restart ui (#$UI_FIXES)"
        sleep 1
        restart_ui
      fi
    fi
    # 主前端与回退 UI 同时开着会抢 /dev/dri/card0，主前端就绪后停掉回退 UI
    if /usr/bin/pgrep -f 'r50x-frontend/app/main.py' >/dev/null 2>&1 && \
       /usr/bin/pgrep -f '/usr/bin/emulationstation' >/dev/null 2>&1; then
      hlog "watchdog: kill fallback ui"
      /usr/bin/systemctl stop emustation.service >/dev/null 2>&1
      /usr/bin/pkill -f '/usr/bin/emulationstation' >/dev/null 2>&1
    fi
  fi
  [ "$PENDING" = "1" ] || continue
  # 等状态稳定 8 秒：本机 HDMI 连接器会周期性上报 1~2 秒的假断开，
  # 窗口太短会导致音频、显示反复切换。
  [ $((NOW - PENDING_AT)) -ge 8 ] || continue
  # 插电视方向要求前端已就绪，避免开机阶段误重启；
  # 拔电视方向必须无条件执行：前端一旦挂掉，这里再等“前端活着”就会永久黑屏。
  if [ "$STATE" = "connected" ]; then
    [ -f "$READY" ] || continue
    # 游戏运行中不重启；游戏退出后 resume 会按当前显示重新初始化。
    if grep -q '"stage": "launching"' "$STATUS" 2>/dev/null; then
      continue
    fi
  fi
  # 同一次状态变化最多处理 4 次，两次之间至少间隔 10 秒。
  [ "$ATTEMPT" -ge 4 ] && continue
  [ $((NOW - LAST_TRY)) -lt 10 ] && continue

  PENDING=0
  ATTEMPT=$((ATTEMPT + 1))
  LAST_TRY="$NOW"

  if [ "$STATE" = "connected" ]; then
    # 关掉内屏，让 KMSDRM 只看到 HDMI，桌面才会输出到电视。
    if [ -n "$DSI_STATUS" ]; then
      echo off > "$DSI_STATUS" 2>/dev/null || true
    fi
    audio_hdmi
    hlog "restart #$ATTEMPT for connected"
  else
    # 内核把内屏连接器标成 disconnected 后不会自行恢复，必须强制拉回。
    if [ -n "$DSI_STATUS" ]; then
      echo on > "$DSI_STATUS" 2>/dev/null || true
    fi
    audio_internal
    hlog "restore #$ATTEMPT for disconnected"
  fi
  sleep 1
  restart_ui
done
