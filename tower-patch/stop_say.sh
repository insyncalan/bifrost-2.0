#!/bin/bash
lead="$1"; shift
exec python3 "$HOME/wo/wo.py" say "$*" --to "$lead" --no-gh
