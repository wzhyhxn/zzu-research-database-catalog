#!/usr/bin/env bash
set -euo pipefail

SKILL_NAME="zzu-research-database-catalog"
SKILL_REL=".agents/skills/${SKILL_NAME}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

MODE=""
VERSION=""
CLIENT=""
PROJECT_ROOT=""
SKILLS_DIR=""
DRY_RUN=0

usage() {
  cat <<EOF
Usage:
  $0 --local   --client <codex|agy|gemini|opencode|kimi|claude|codebuddy> [--project-root DIR] [--dry-run]
  $0 --version <vX.Y.Z> --client <client> [--project-root DIR] [--dry-run]
  $0 --local|--version <vX.Y.Z> --skills-dir DIR [--dry-run]
EOF
  exit 2
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --local) MODE="local"; shift ;;
    --version) MODE="version"; VERSION="${2:-}"; shift 2 ;;
    --client) CLIENT="${2:-}"; shift 2 ;;
    --project-root) PROJECT_ROOT="${2:-}"; shift 2 ;;
    --skills-dir) SKILLS_DIR="${2:-}"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage ;;
    *) echo "Unknown option: $1" >&2; usage ;;
  esac
done

[[ -n "$MODE" ]] || usage
[[ "$MODE" != version || "$VERSION" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || usage
[[ -z "$PROJECT_ROOT" || -d "$PROJECT_ROOT" ]] || usage

if [[ -z "$SKILLS_DIR" ]]; then
  [[ -n "$CLIENT" ]] || usage
  if [[ -n "$PROJECT_ROOT" ]]; then
    case "$CLIENT" in
      claude) SKILLS_DIR="${PROJECT_ROOT}/.claude/skills" ;;
      codebuddy) SKILLS_DIR="${PROJECT_ROOT}/.codebuddy/skills" ;;
      codex|agy|gemini|opencode|kimi) SKILLS_DIR="${PROJECT_ROOT}/.agents/skills" ;;
      *) echo "Unsupported client: $CLIENT" >&2; exit 2 ;;
    esac
  else
    case "$CLIENT" in
      codex) SKILLS_DIR="${HOME}/.agents/skills" ;;
      agy) SKILLS_DIR="${HOME}/.gemini/config/skills" ;;
      gemini) SKILLS_DIR="${HOME}/.gemini/skills" ;;
      opencode) SKILLS_DIR="${XDG_CONFIG_HOME:-${HOME}/.config}/opencode/skills" ;;
      kimi) SKILLS_DIR="${HOME}/.kimi/skills" ;;
      claude) SKILLS_DIR="${HOME}/.claude/skills" ;;
      codebuddy) SKILLS_DIR="${HOME}/.codebuddy/skills" ;;
      *) echo "Unsupported client: $CLIENT" >&2; exit 2 ;;
    esac
  fi
fi

TARGET="${SKILLS_DIR}/${SKILL_NAME}"
if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "[dry-run] Would install ${SKILL_NAME} (${MODE}${VERSION:+ $VERSION}) -> ${TARGET}"
  exit 0
fi

[[ ! -L "$SKILLS_DIR" && ! -L "$TARGET" ]] || { echo "Refusing symlink" >&2; exit 1; }
mkdir -p "$SKILLS_DIR"
SKILLS_DIR="$(cd "$SKILLS_DIR" && pwd -P)"
TARGET="$SKILLS_DIR/$SKILL_NAME"
[[ "$SKILLS_DIR" != / && ( ! -e "$TARGET" || -d "$TARGET" ) ]] || usage
if [[ "$MODE" == local && "$TARGET" == "$(cd "$REPO_ROOT/$SKILL_REL" && pwd -P)" ]]; then
  echo "Local source already installed in this project" >&2
  exit 1
fi
STAGE="$(mktemp -d "$SKILLS_DIR/../.zzu-stage.XXXXXXXX")"
trap 'rm -rf "$STAGE"' EXIT

STAGED_SKILL="${STAGE}/${SKILL_NAME}"
if [[ "$MODE" == "local" ]]; then
  cp -R "${REPO_ROOT}/${SKILL_REL}" "$STAGED_SKILL"
  find "$STAGED_SKILL" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
else
  git -C "$REPO_ROOT" show-ref --verify --quiet "refs/tags/${VERSION}" || {
    echo "Tag ${VERSION} not found in local repository." >&2
    exit 1
  }
  mkdir -p "${STAGE}/unpacked"
  git -C "$REPO_ROOT" archive --format=tar "refs/tags/$VERSION" -- "$SKILL_REL" | tar -x -C "${STAGE}/unpacked"
  STAGED_SKILL="${STAGE}/unpacked/${SKILL_REL}"
fi

for req in SKILL.md scripts/catalog.py assets/catalog.jsonl assets/snapshot.json references/data-model.md; do
  [[ -f "${STAGED_SKILL}/${req}" ]] || { echo "Missing ${req}" >&2; exit 1; }
done

BACKUP=""
if [[ -e "$TARGET" ]]; then
  if diff -qr -x __pycache__ -x '*.pyc' -x '*.pyo' "$STAGED_SKILL" "$TARGET" >/dev/null; then
    echo "Unchanged $TARGET"
    exit 0
  fi
  BACKUP_ROOT="$(dirname "$SKILLS_DIR")/skill-backups/${SKILL_NAME}"
  [[ ! -L "$(dirname "$BACKUP_ROOT")" && ! -L "$BACKUP_ROOT" ]] || exit 1
  mkdir -p "$BACKUP_ROOT"
  BACKUP="${BACKUP_ROOT}/backup-$(date +%Y%m%d-%H%M%S)-${STAGE##*.}"
  mv "$TARGET" "$BACKUP"
fi

if ! mv "$STAGED_SKILL" "$TARGET"; then
  if [[ -n "$BACKUP" && ! -e "$TARGET" ]]; then mv "$BACKUP" "$TARGET"; fi
  exit 1
fi
echo "Installed ${SKILL_NAME} -> ${TARGET}${BACKUP:+ (backup: ${BACKUP})}"
