#!/bin/bash
p() { curl -s -X POST localhost:8795$1 -H 'Content-Type: application/json' -d "$2" > /dev/null; }
p /api/task '{"topic":"Dev","task":{"title":"Design the schema","id":"aa0001","group":"Phase 1","kind":"dev","status":"todo"}}'
p /api/task '{"topic":"Dev","task":{"title":"Write migrations","id":"aa0002","group":"Phase 1","kind":"dev","depends":"aa0001"}}'
p /api/task '{"topic":"Dev","task":{"title":"Weekly sync","id":"aa0003","group":"Phase 2","kind":"meeting"}}'
p /api/task '{"topic":"Dev","task":{"title":"Loose item","id":"aa0004","kind":"doc"}}'
curl -s -X POST localhost:8795/api/task -H 'Content-Type: application/json' -d '{"topic":"Dev","task":{"title":"Design the schema","id":"aa0001","group":"Phase 1","kind":"dev","archived":"1"}}'
