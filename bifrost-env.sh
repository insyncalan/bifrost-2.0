# Source this before engine runs on a Mac:  source bifrost-env.sh
# Puts the pinned Node (the version in .nvmrc) first in PATH for THIS shell only.
# Changes nothing else: no ~/.zshrc, no ~/.local/bin, no global PATH.
_bf_src=""
if [ -n "${BASH_SOURCE:-}" ]; then _bf_src="${BASH_SOURCE}"
elif [ -n "${ZSH_VERSION:-}" ]; then eval '_bf_src="${(%):-%x}"'
fi
if [ -n "$_bf_src" ]; then _bf_dir=$(cd -P -- "$(dirname -- "$_bf_src")" 2>/dev/null && pwd); else _bf_dir=$PWD; fi
_bf_ver=""
[ -r "$_bf_dir/.nvmrc" ] && _bf_ver=$(tr -d 'v \r\n' < "$_bf_dir/.nvmrc")
if [ -z "$_bf_ver" ]; then
  echo "bifrost-env: cannot read .nvmrc next to bifrost-env.sh"; unset _bf_src _bf_dir _bf_ver; return 1
fi
BIFROST_NODE_DIR="$HOME/.local/opt/node-v$_bf_ver"
export BIFROST_NODE_DIR
if [ ! -x "$BIFROST_NODE_DIR/bin/node" ]; then
  echo "bifrost-env: node $_bf_ver not found at $BIFROST_NODE_DIR/bin/node (see README: Mac: Node $_bf_ver)"; unset _bf_src _bf_dir _bf_ver; return 1
fi
_bf_got=$("$BIFROST_NODE_DIR/bin/node" --version 2>/dev/null)
if [ "$_bf_got" != "v$_bf_ver" ]; then
  echo "bifrost-env: $BIFROST_NODE_DIR/bin/node is ${_bf_got:-not runnable}, .nvmrc wants v$_bf_ver"; unset _bf_src _bf_dir _bf_ver _bf_got; return 1
fi
PATH="$BIFROST_NODE_DIR/bin:$PATH"
export PATH
echo "bifrost-env: node $_bf_got at $BIFROST_NODE_DIR/bin/node"
unset _bf_src _bf_dir _bf_ver _bf_got
