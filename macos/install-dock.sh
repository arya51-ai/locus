#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${HOME}/Applications/Locus.app"
mkdir -p "${HOME}/Applications"
rm -rf "$DEST"
ditto "$ROOT/macos/Locus.app" "$DEST"
cat > "$DEST/Contents/MacOS/Locus" <<EOF
#!/usr/bin/env bash
set -euo pipefail
export PATH="/Library/Frameworks/Python.framework/Versions/3.13/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:\$PATH"
export LOCUS_ROOT="$ROOT"
exec "\$LOCUS_ROOT/macos/Locus.app/Contents/MacOS/Locus" "\$@"
EOF
chmod +x "$DEST/Contents/MacOS/Locus"
echo "Installed $DEST"
echo "Pin Locus to the Dock from Applications if you want it there."
