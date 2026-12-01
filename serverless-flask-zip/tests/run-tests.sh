#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Pure Zip Serverless Flask Acceptance & Smoke Test Suite
# Tests Lambda Zip Dynamic Endpoints and S3 Static Bypass Endpoints
# ==============================================================================

TARGET_URL="${1:-}"
if [ -z "$TARGET_URL" ]; then
    if [ -f "terraform.tfstate" ] || command -v tofu >/dev/null 2>&1; then
        TARGET_URL="$(tofu output -raw website_url 2>/dev/null || terraform output -raw website_url 2>/dev/null || true)"
    fi
fi

if [ -z "$TARGET_URL" ]; then
    echo "Usage: $0 <TARGET_URL> [RESOLVE_IP]"
    echo "Example: $0 https://app.example.com"
    exit 1
fi

TARGET_URL="${TARGET_URL%/}"
RESOLVE_IP="${2:-${RESOLVE_IP:-}}"

DOMAIN=$(echo "$TARGET_URL" | awk -F[/:] '{print $4}')
CURL_EXTRA=()
if [ -n "$RESOLVE_IP" ]; then
    CURL_EXTRA=(--resolve "${DOMAIN}:443:${RESOLVE_IP}")
fi

echo "========================================================================"
echo "🧪 Running Pure Zip Serverless Flask Test Suite against: $TARGET_URL"
if [ -n "$RESOLVE_IP" ]; then
    echo "🔗 Overriding DNS resolution: ${DOMAIN} -> ${RESOLVE_IP}"
fi
echo "========================================================================"

FAILED=0

check_endpoint() {
    local name="$1"
    local path="$2"
    local expected_code="$3"
    local check_content="${4:-}"

    echo -n "Checking $name ($path)... "
    local output
    local http_code
    output=$(curl -sS -i "${CURL_EXTRA[@]}" "$TARGET_URL$path" 2>/dev/null || true)
    http_code=$(echo "$output" | grep -E '^HTTP/[123.]+ ' | tail -n1 | awk '{print $2}')

    if [ "$http_code" != "$expected_code" ]; then
        echo "❌ FAILED (Expected HTTP $expected_code, got $http_code)"
        FAILED=$((FAILED + 1))
        return
    fi

    if [ -n "$check_content" ]; then
        if echo "$output" | grep -qi "$check_content"; then
            echo "✅ PASS (HTTP $http_code, Matched: '$check_content')"
        else
            echo "❌ FAILED (HTTP $http_code, NOT found: '$check_content')"
            FAILED=$((FAILED + 1))
        fi
    else
        echo "✅ PASS (HTTP $http_code)"
    fi
}

echo ""
echo "--- [1. Dynamic Endpoints via Lambda & Cognito Auth Status Detection] ---"
ENABLE_COGNITO="${ENABLE_COGNITO:-}"
if [ -z "$ENABLE_COGNITO" ]; then
    if curl -sS "${CURL_EXTRA[@]}" "$TARGET_URL/api/status" 2>/dev/null | grep -q '"cognito_auth_enforced":false'; then
        ENABLE_COGNITO="false"
    else
        ENABLE_COGNITO="true"
    fi
fi
echo "Cognito Auth Enforced: $ENABLE_COGNITO"

check_endpoint "Readiness Probe (Unauthenticated Allowed)" "/healthz" 200 "healthy"

if [ "$ENABLE_COGNITO" = "true" ]; then
    check_endpoint "Unauthenticated Root (Redirect to Cognito Login)" "/" 302 "location:.*amazoncognito.com/login"
    check_endpoint "Passkey Registration Link (/register_passkey)" "/register_passkey" 302 "location:.*amazoncognito.com/passkeys/add"
    check_endpoint "Unauthenticated Status API (Blocked with 401 & Client IP)" "/api/status" 401 "client_ip"
else
    check_endpoint "Guest Root Access (Allowed with 200 OK)" "/" 200 "Serverless Flask"
    check_endpoint "Guest Status API (Allowed with 200 OK & Status)" "/api/status" 200 '"status":"ok"'
fi

echo ""
echo "--- [2. Static Assets Bypass to S3 (Lambda Uninvoked)] ---"
check_endpoint "Robots.txt" "/robots.txt" 200 "User-agent: *"
check_endpoint "Favicon.ico" "/favicon.ico" 200 ""
check_endpoint "Sitemap.xml" "/sitemap.xml" 200 "urlset"
check_endpoint "Security.txt" "/.well-known/security.txt" 200 "security@"
check_endpoint "CSS Stylesheet" "/static/css/style.css" 200 ":root"
check_endpoint "SVG Logo" "/static/images/logo.svg" 200 "<svg"

echo ""
echo "--- [3. Edge Security WAF Protection] ---"
check_endpoint "WAF Sensitive Path Blocking" "/.env" 403 ""

echo ""
echo "========================================================================"
if [ "$FAILED" -eq 0 ]; then
    echo "🎉 ALL TESTS PASSED SUCCESSFULLY!"
    exit 0
else
    echo "❌ $FAILED TEST(S) FAILED"
    exit 1
fi
