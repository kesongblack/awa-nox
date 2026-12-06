#!/bin/bash
# Tune the ONLYOFFICE container (awa-onlyoffice) for a slow phone link.
# Safe to run again; originals kept as *.awa-orig inside the container.
#  1. Editor pages: the 30 s "connection is too slow" timer -> 180 s
#     (also RequireJS waitSeconds), and the pre-compressed .gz copies rebuilt.
#  2. Stable cache tag: the editor's file URLs carry a random tag made at every
#     container start, so each Docker restart made phones download ~4 MB again.
#     The tag is now a fingerprint of the installed files: it changes only when
#     the image (or this patch) changes.
# Run from Windows Git Bash or WSL:  bash _oo_tune.sh
D=docker
command -v docker >/dev/null 2>&1 || D="/mnt/c/Program Files/Docker/Docker/resources/bin/docker.exe"
"$D" exec -i awa-onlyoffice bash -s <<'EOS'
set -e
W=/var/www/onlyoffice/documentserver
cd $W/web-apps/apps
for f in $(grep -l "requireTimeoutID" */*/index*.html); do
  [ -f "$f.awa-orig" ] || cp -p "$f" "$f.awa-orig"
  [ -f "$f.gz" ] && [ ! -f "$f.gz.awa-orig" ] && cp -p "$f.gz" "$f.gz.awa-orig"
  chmod u+w "$f" "$f.gz" 2>/dev/null || true
  sed -i -e 's/}, 30000);/}, 180000);/' -e 's/waitSeconds: 30,/waitSeconds: 180,/' "$f"
  gzip -9 -n -c "$f" > "$f.gz"
  chown ds:ds "$f" "$f.gz"; chmod 444 "$f" "$f.gz"
  echo "patched $f: $(grep -c '180000' "$f") timer, $(grep -c 'waitSeconds: 180' "$f") wait"
done
# stable cache tag at every start
R=/app/ds/run-document-server.sh
[ -f $R.awa-orig ] || cp -p $R $R.awa-orig
cat > /usr/local/bin/awa-cache-tag <<'EOT'
#!/bin/sh
W=/var/www/onlyoffice/documentserver
{ cat $W/web-apps/apps/api/documents/api.js.tpl $W/sdkjs/word/sdk-all-min.js $W/web-apps/apps/documenteditor/main/index.html $W/sdkjs/common/AllFonts.js; ls -R $W/sdkjs-plugins; } 2>/dev/null | md5sum | cut -c1-32
EOT
chmod 755 /usr/local/bin/awa-cache-tag
if ! grep -q "flush-cache -h" $R; then
  sed -i 's|^start_process documentserver-flush-cache -r false|start_process documentserver-flush-cache -h "$(/usr/local/bin/awa-cache-tag)" -r false|' $R
fi
grep -n "flush-cache" $R
# the font and plugin start-up steps call flush-cache with no tag: make the default the stable one
F=/usr/bin/documentserver-flush-cache
[ -f $F.awa-orig ] || cp -p $F $F.awa-orig
grep -q awa-cache-tag $F || sed -i 's|^HASH=${HASH:-$(date|HASH=${HASH:-$(/usr/local/bin/awa-cache-tag 2>/dev/null)}\nHASH=${HASH:-$(date|' $F
grep -n "^HASH=" $F
TAG=$(/usr/local/bin/awa-cache-tag)
documentserver-flush-cache -h "$TAG" -r false
nginx -t 2>&1 | tail -1
service nginx reload >/dev/null 2>&1 || nginx -s reload
echo "cache tag now: $(cat /etc/nginx/includes/ds-cache.conf)"
EOS
