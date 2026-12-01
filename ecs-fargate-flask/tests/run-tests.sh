#!/usr/bin/env bash
# ==============================================================================
# Comprehensive Smoke Test Suite for Amazon ECS on AWS Fargate Starter Kit
# ==============================================================================

set -euo pipefail

BASE_URL="${1:-}"
if [ -z "$BASE_URL" ]; then
  if [ -f "terraform.tfstate" ] || command -v tofu >/dev/null 2>&1; then
    BASE_URL="$(tofu output -raw website_url 2>/dev/null || terraform output -raw website_url 2>/dev/null || true)"
  fi
fi

if [ -z "$BASE_URL" ]; then
  echo "Usage: $0 <BASE_URL>" >&2
  echo "Example: $0 https://app.example.com" >&2
  exit 1
fi

BASE_URL="${BASE_URL%/}"
echo "======================================================================"
echo "🎯 ECS Fargate Smoke Test Suite"
echo "Target URL: $BASE_URL"
echo "======================================================================"

PASSED=0
FAILED=0

assert_status() {
  local test_name="$1"
  local url="$2"
  local expected_status="$3"
  local extra_args="${4:-}"

  printf "  [TEST] %-55s ... " "$test_name"
  HTTP_CODE=$(curl -sk -o /dev/null -w "%{http_code}" $extra_args "$url")
  if [ "$HTTP_CODE" = "$expected_status" ]; then
    echo "✅ PASS (HTTP $HTTP_CODE)"
    PASSED=$((PASSED + 1))
  else
    echo "❌ FAIL (Expected $expected_status, got $HTTP_CODE)"
    FAILED=$((FAILED + 1))
  fi
}

assert_header() {
  local test_name="$1"
  local url="$2"
  local expected_header="$3"
  local extra_args="${4:-}"

  printf "  [TEST] %-55s ... " "$test_name"
  HEADERS=$(curl -skI $extra_args "$url")
  if echo "$HEADERS" | grep -iq "$expected_header"; then
    echo "✅ PASS (Header: $expected_header)"
    PASSED=$((PASSED + 1))
  else
    echo "❌ FAIL (Missing header: $expected_header)"
    FAILED=$((FAILED + 1))
  fi
}

assert_json_field() {
  local test_name="$1"
  local url="$2"
  local jq_expr="$3"
  local expected_val="$4"

  printf "  [TEST] %-55s ... " "$test_name"
  ACTUAL_VAL=$(curl -sk "$url" | jq -r "$jq_expr" 2>/dev/null || echo "jq_err")
  if [ "$ACTUAL_VAL" = "$expected_val" ]; then
    echo "✅ PASS ($jq_expr == $expected_val)"
    PASSED=$((PASSED + 1))
  else
    echo "❌ FAIL ($jq_expr expected $expected_val, got $ACTUAL_VAL)"
    FAILED=$((FAILED + 1))
  fi
}

echo ""
echo "--- 1. Availability & Health Check ---"
assert_status "Root URL (Authentication Challenge / Redirect)" "$BASE_URL/" "302"
assert_status "Health Check endpoint (/healthz)" "$BASE_URL/healthz" "200"
assert_json_field "Health Check JSON status" "$BASE_URL/healthz" ".status" "healthy"

echo ""
echo "--- 2. Always-on Container & Background Worker (No Freeze Verification) ---"
assert_status "Background status endpoint (/api/background-status)" "$BASE_URL/api/background-status" "200"
assert_json_field "cgroup_freeze is false" "$BASE_URL/api/background-status" ".cgroup_freeze" "false"
assert_json_field "Execution platform is Fargate" "$BASE_URL/api/background-status" ".execution_platform" "Amazon ECS on AWS Fargate"

echo ""
echo "--- 3. Static Assets Bypass (S3 via CloudFront OAC) ---"
assert_status "Static CSS (/static/css/style.css)" "$BASE_URL/static/css/style.css" "200"
assert_status "Favicon (/favicon.ico)" "$BASE_URL/favicon.ico" "200"
assert_status "Robots.txt (/robots.txt)" "$BASE_URL/robots.txt" "200"
assert_status "Sitemap.xml (/sitemap.xml)" "$BASE_URL/sitemap.xml" "200"
assert_status "Security.txt (/.well-known/security.txt)" "$BASE_URL/.well-known/security.txt" "200"

echo ""
echo "--- 4. Security & Deployment Headers ---"
assert_header "Execution Environment Header" "$BASE_URL/healthz" "x-execution-env: Amazon ECS on AWS Fargate"
assert_header "Deployment Source Header" "$BASE_URL/healthz" "x-deployment-source:"
assert_header "HSTS Security Header" "$BASE_URL/" "Strict-Transport-Security"
assert_header "X-Content-Type-Options" "$BASE_URL/" "X-Content-Type-Options: nosniff"

echo ""
echo "--- 5. Security & Boundary Defense ---"
assert_status "WAF SQL Injection Block" "$BASE_URL/?id=1'%20OR%20'1'='1" "403"
assert_status "WAF Bad User-Agent Block" "$BASE_URL/" "403" "-A sqlmap"

echo "======================================================================"
echo "📊 Test Results: $PASSED passed, $FAILED failed"
echo "======================================================================"

if [ "$FAILED" -gt 0 ]; then
  exit 1
fi
echo "🎉 ALL TESTS PASSED!"
