#!/usr/bin/env bash
set -euo pipefail

if [ $# -lt 1 ]; then
  echo "Usage: $0 <BASE_URL>"
  exit 1
fi

BASE_URL="${1%/}"

request() {
  local method="$1"
  local path="$2"
  local expected_status="$3"
  local data="${4:-}"

  local tmp_body
  tmp_body="$(mktemp)"

  local status
  if [ -n "$data" ]; then
    status="$(curl -sS -o "$tmp_body" -w "%{http_code}" -X "$method" \
      -H "Content-Type: application/json" -d "$data" "${BASE_URL}${path}")"
  else
    status="$(curl -sS -o "$tmp_body" -w "%{http_code}" -X "$method" "${BASE_URL}${path}")"
  fi

  local body
  body="$(cat "$tmp_body")"
  rm -f "$tmp_body"

  echo "$method $path -> HTTP $status"
  if [ "$status" != "$expected_status" ]; then
    echo "Expected HTTP $expected_status, got $status"
    echo "Response: $body"
    exit 1
  fi

  LAST_BODY="$body"
}

echo "Running smoke test against ${BASE_URL}..."

request GET "/health" "200"
request POST "/repos" "201" '{"owner":"octocat","name":"Hello-World"}'

REPO_ID="$(echo "$LAST_BODY" | tr -d ' \n\r' | grep -oE '"id":[0-9]+' | head -n1 | cut -d: -f2)"
echo "Registered repo id=${REPO_ID}"

request POST "/repos/${REPO_ID}/sync" "201"
request GET "/repos/${REPO_ID}" "200"
request GET "/repos" "200"
request GET "/repos/${REPO_ID}/trend?days=30" "200"
request POST "/sync" "200"
request DELETE "/repos/${REPO_ID}" "204"

echo "Smoke test passed!"
