#!/bin/bash
SECRET=$(python3 -c "import json;print(json.load(open('/home/rocal/AWA-data/onlyoffice.json'))['jwt'])")
D="/mnt/c/Program Files/Docker/Docker/resources/bin/docker.exe"
"$D" rm -f awa-onlyoffice >/dev/null 2>&1
"$D" run -d --name awa-onlyoffice --restart unless-stopped -p 127.0.0.1:8790:80 \
  -e JWT_ENABLED=true -e JWT_SECRET="$SECRET" -e ALLOW_PRIVATE_IP_ADDRESS=true -e ALLOW_META_IP_ADDRESS=true \
  onlyoffice/documentserver:latest
# slow-link tuning (longer load timer, stable cache tag); waits for the container to come up
for i in $(seq 1 60); do "$D" exec awa-onlyoffice test -f /app/ds/run-document-server.sh 2>/dev/null && break; sleep 2; done
bash "$(dirname "$0")/_oo_tune.sh"
