#!/bin/bash
curl -s -X POST localhost:8795/api/chat -H 'Content-Type: application/json' -d '{"cid":"pend1","topic":"Dev","conv":"general","text":"Write me a long, detailed essay about project planning with ten sections."}' > /dev/null
sleep 0.5
echo "pending while running: $(curl -s 'localhost:8795/api/chat/pending?topic=Dev&conv=general')"
for i in $(seq 1 60); do r=$(curl -s localhost:8795/api/chatjob/pend1); case "$r" in *done*) break;; esac; sleep 1; done
echo "pending after done: $(curl -s 'localhost:8795/api/chat/pending?topic=Dev&conv=general')"
