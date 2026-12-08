#!/usr/bin/env bash
# FDE kit installer. Runs ON the box from the unpacked kit. One role, one command, everything configured.
# Usage: bash install.sh <role> [--check]   roles: cap stark banner parker hawkeye
# Never copies or prints secrets. Credentials are listed by NAME at the end as [A] items for Alan.
set -euo pipefail
KIT="$(cd "$(dirname "$0")" && pwd)"
ROLE="${1:?role}"; MODE="${2:-}"
[ -f "$KIT/roles/$ROLE.env" ] || { echo "unknown role $ROLE"; exit 2; }
. "$KIT/roles/$ROLE.env"
H="$HOME_DIR"; STAMP="$(TZ=Asia/Dubai date +%d-%m-%H%M)"; BK="$H/ag/kit-backup-$STAMP"
say(){ printf '[%s] %s\n' "$ROLE" "$*"; }
# 1 verify the kit itself (manifest md5)
(cd "$KIT" && md5sum -c MANIFEST.md5 --quiet) || { say "KIT CORRUPT: manifest md5 mismatch, stop"; exit 2; }
say "kit $(cat "$KIT/VERSION") manifest ok"
[ "$MODE" = "--check" ] && { exec bash "$KIT/verify.sh" "$ROLE"; }
# 2 base tools
for t in python3 git tmux tar flock gh node; do command -v $t >/dev/null || say "MISSING tool: $t (base image step, not installed by kit)"; done
# 3 back up what we overwrite (never delete)
mkdir -p "$BK" "$H/wo/hooks" "$H/.claude/hooks" "$H/memory-hook" "$H/bin" "$H/wo/state/break" "$H/ag"
for f in wo/hooks .claude/hooks .claude/settings.json memory-hook; do [ -e "$H/$f" ] && cp -a "$H/$f" "$BK/" 2>/dev/null || true; done
# 4 files
cp -a "$KIT/files/wo/hooks/." "$H/wo/hooks/"
cp -a "$KIT/files/claude/hooks/." "$H/.claude/hooks/"
cp -a "$KIT/files/memory-hook/." "$H/memory-hook/"
mkdir -p "$H/dev.env"; [ -e "$H/dev.env/CLAUDE.md" ] && cp -a "$H/dev.env/CLAUDE.md" "$BK/CLAUDE.md.old"; cp "$KIT/files/dev.env/CLAUDE.md" "$H/dev.env/CLAUDE.md"
cp -a "$KIT/files/bin/." "$H/bin/"; chmod +x "$H"/bin/job_done.sh "$H"/wo/hooks/*.sh "$H"/wo/hooks/*.py "$H"/.claude/hooks/*.py
# 5 settings.json rendered from template + role permissions, validated before it replaces the old one
python3 - "$KIT" "$H" "$LEAD_NAME" "$BROWSER_SLOTS" "$PRE_CI_STOP" <<'PY'
import json,sys
kit,h,lead,slots,preci=sys.argv[1:6]
r=lambda t:t.replace("__HOME__",h).replace("__LEAD__",lead).replace("__SLOTS__",slots)
s=json.loads(r(open(kit+"/settings.template.json").read()))
p=json.loads(r(open(kit+"/permissions.template.json").read()))
s["permissions"]["allow"]=p["allow"]; s["permissions"]["deny"]=p["deny"]
if preci=="yes":
    s["hooks"]["Stop"].append({"hooks":[{"type":"command","timeout":330,"command":"/usr/bin/python3 "+h+"/work/bifrost-2.0/tools/stop_hook_pre_ci.py --cmd 'python3 tools/pre_ci.py {facts} --repo {repo} --no-gate'"}]})
open(h+"/.claude/settings.json.new","w").write(json.dumps(s,indent=2))
PY
python3 -c "import json;json.load(open('$H/.claude/settings.json.new'))" && mv "$H/.claude/settings.json.new" "$H/.claude/settings.json"
# 6 profile (idempotent)
grep -q 'SHIELD_LIB=' "$H/.profile" 2>/dev/null || echo "export SHIELD_LIB=$H/shield-lib" >> "$H/.profile"
grep -q 'CREAITE_BROWSER_SLOTS=' "$H/.profile" 2>/dev/null || echo "export CREAITE_BROWSER_SLOTS=$BROWSER_SLOTS" >> "$H/.profile"
# 6b git identity + clone through the gh login the tower installed (no token is typed or printed)
if gh auth status >/dev/null 2>&1; then
  gh auth setup-git >/dev/null 2>&1 || true; git config --global user.name clark; git config --global user.email "noreply@clark.local"
  [ -d "$H/dev.env/clark/.git" ] || gh repo clone insyncalan/clark "$H/dev.env/clark" >/dev/null 2>&1 && say "clark clone ok" || say "clark clone NOT DONE"
else say "gh not logged in: tower step did not run"; fi
# 7 rules + library + tmux are pulled by the tower orchestrator (fde-install) before this script runs; checked in verify.sh
[ -x "$H/bin/install-tmux-standard" ] && "$H/bin/install-tmux-standard" >/dev/null 2>&1 || true
bash "$KIT/verify.sh" "$ROLE"
cat <<EOT

STILL ALAN'S: the claude login on this box (run claude once and sign in). Everything else is in the kit.
Backup of replaced files: $BK
EOT
