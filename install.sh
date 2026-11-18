#!/usr/bin/env bash
# chaos-flow 安装脚本：把 Codex 资产铺到全局，并在指定项目里初始化工作流。
#
#   ./install.sh --dry-run                          # 只看会做什么
#   ./install.sh                                    # 安装包 + 全局 Codex 资产
#   ./install.sh --project ~/Projects/CameraStudio  # 同时初始化一个项目
#
# 全局 Codex 资产默认不覆盖已有文件（--force 覆盖）。
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
SKILLS_HOME="${SKILLS_HOME:-$HOME/.agents/skills}"
PYTHON="${PYTHON:-python3}"
FORCE=0
DRY=0
PROJECT=""

while [ $# -gt 0 ]; do
  case "$1" in
    --force) FORCE=1 ;;
    --dry-run) DRY=1 ;;
    --project|--project) PROJECT="${2:?--project 需要路径}"; shift ;;
    --project=*) PROJECT="${1#*=}" ;;
    --codex-home|--codex-home) CODEX_HOME="${2:?}"; shift ;;
    --codex-home=*) CODEX_HOME="${1#*=}" ;;
    --skills-home|--skills-home) SKILLS_HOME="${2:?}"; shift ;;
    --skills-home=*) SKILLS_HOME="${1#*=}" ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) echo "未知参数：$1" >&2; exit 2 ;;
  esac
  shift
done

step() { printf '\n== %s ==\n' "$1"; }

step "检查环境"
"$PYTHON" -c 'import sys; assert sys.version_info >= (3,10), sys.version; print("python", sys.version.split()[0])'
"$PYTHON" -c 'import yaml; print("PyYAML", yaml.__version__)' 2>/dev/null || {
  echo "缺少 PyYAML：$PYTHON -m pip install PyYAML" >&2; exit 1;
}
"$PYTHON" -c 'import sqlite3; c=sqlite3.connect(":memory:"); c.execute("create virtual table t using fts5(a)"); print("sqlite", sqlite3.sqlite_version, "FTS5 OK")' \
  || { echo "当前 Python 的 SQLite 没有 FTS5，换一个 Python 再装" >&2; exit 1; }

if [ "$DRY" -eq 0 ]; then
  step "安装 chaos-flow 包"
  "$PYTHON" -m pip install -e "$REPO"
else
  step "（dry-run）跳过 pip install"
fi

step "安装全局 Codex 资产 → $CODEX_HOME"
install_file() {
  local src="$1" dest="$2"
  if [ -e "$dest" ] && [ "$FORCE" -eq 0 ]; then
    echo "  跳过（已存在）$dest"
    return
  fi
  if [ "$DRY" -eq 1 ]; then
    echo "  [dry-run] $src → $dest"
    return
  fi
  mkdir -p "$(dirname "$dest")"
  cp "$src" "$dest"
  echo "  写入 $dest"
}

install_file "$REPO/codex/global/AGENTS.md" "$CODEX_HOME/AGENTS.md"
install_file "$REPO/codex/global/config.toml" "$CODEX_HOME/config.toml"

for agent in "$REPO"/codex/global/agents/*.toml; do
  install_file "$agent" "$CODEX_HOME/agents/$(basename "$agent")"
done

for skill_dir in "$REPO"/codex/skills/*/; do
  name="$(basename "$skill_dir")"
  install_file "$skill_dir/SKILL.md" "$SKILLS_HOME/$name/SKILL.md"
  # 给项目内安装留个可复用的位置（Codex 全局默认读 ~/.agents/skills）
  :
done

if [ -n "$PROJECT" ]; then
  step "初始化项目工作流 → $PROJECT"
  mkdir -p "$PROJECT"
  if [ "$DRY" -eq 1 ]; then
    echo "  [dry-run] chaos --root $PROJECT init --with-codex-templates"
  else
    ( cd "$PROJECT" && chaos init --with-codex-templates )
  fi
fi

step "完成"
cat <<'TIP'
下一步：
  1. 项目里执行：chaos init --with-codex-templates
  2. 起任务：    chaos new "要实现的目标" --tags <风险标签>
  3. 看下一步：  chaos status TASK-001
  4. 自检：      chaos validate
记忆 MCP 已注册在 ~/.codex/config.toml 的 [mcp_servers.chaos_memory]。
TIP
