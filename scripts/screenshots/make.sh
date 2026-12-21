#!/usr/bin/env bash
# Regenerate docs/screenshots/*.png from the demo page (made-up data, no real home).
# Needs Node.js (for the icon paths) and Chromium; set CHROME=/path/to/chrome if it isn't on PATH.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
out="$root/docs/screenshots"
mkdir -p "$out"
chrome="${CHROME:-$(command -v chromium || command -v chromium-browser || command -v google-chrome)}"

work="$(mktemp -d)"
trap 'rm -rf "$work" "$here/icons.js"' EXIT
(cd "$work" && npm init -y >/dev/null && npm install --silent @mdi/js@7)
node --input-type=module -e "
import fs from 'node:fs';
const { createRequire } = await import('node:module');
const mdi = createRequire(import.meta.url)('$work/node_modules/@mdi/js/commonjs/mdi.js');
const text = fs.readFileSync('$root/custom_components/home_alerts/frontend/panel.js', 'utf8')
  + fs.readFileSync('$here/demo.html', 'utf8');
const names = [...new Set(text.match(/mdi:[a-z0-9-]+/g))];
const camel = (n) => 'mdi' + n.slice(4).split('-').map((p) => p[0].toUpperCase() + p.slice(1)).join('');
const map = Object.fromEntries(names.filter((n) => mdi[camel(n)]).map((n) => [n, mdi[camel(n)]]));
fs.writeFileSync('$here/icons.js', 'window.MDI = ' + JSON.stringify(map) + ';');
"

# Chromium refuses ES modules from file://, so serve the repository locally.
port=8765
python3 -m http.server "$port" --bind 127.0.0.1 --directory "$root" >/dev/null 2>&1 &
server=$!
trap 'kill $server; rm -rf "$work" "$here/icons.js"' EXIT
sleep 1

shot() { # name query width height
  "$chrome" --headless=new --no-sandbox --disable-gpu --hide-scrollbars \
    --force-device-scale-factor=2 --window-size="$3,$4" --virtual-time-budget=4000 \
    --screenshot="$out/$1.png" "http://127.0.0.1:$port/scripts/screenshots/demo.html?$2" 2>/dev/null
  echo "$out/$1.png"
}
shot now "tab=now" 1200 900
shot recommended "tab=recommended" 1200 1150
shot rules "tab=rules" 1200 1150
shot rule-info "tab=rules&info=1" 1200 1000
shot automations "tab=automations" 1200 1000
shot activity "tab=activity" 1200 1000
shot now-dark "tab=now&theme=dark" 1200 900
shot phone "tab=now&narrow=1" 420 860

# Shrink for the README (needs Pillow; skipped otherwise).
python3 - "$out" <<'PY' || echo "Pillow not installed: screenshots left full size"
import glob, sys
from PIL import Image
for path in glob.glob(f"{sys.argv[1]}/*.png"):
    im = Image.open(path).convert("RGB")
    im = im.resize((im.width * 3 // 4, im.height * 3 // 4), Image.LANCZOS)
    im.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG).save(path, optimize=True)
PY
