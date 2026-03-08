#!/bin/bash

# Test script for Contexto RAG improvements
# This script tests the backend API directly

set -e

BACKEND_URL="http://localhost:8000"
EMAIL="support@shopmax.com"
PASSWORD="shopmax2024"

echo "=========================================="
echo "Contexto RAG Improvements Test"
echo "=========================================="
echo ""

# Check if backend is running
echo "Checking if backend is running..."
if ! curl -s -f "${BACKEND_URL}/docs" > /dev/null; then
    echo "❌ Backend is not running on ${BACKEND_URL}"
    echo "Please start it with: cd backend && uvicorn app.main:app --reload --port 8000"
    exit 1
fi
echo "✅ Backend is running"
echo ""

# Test 1: Login
echo "=========================================="
echo "Test 1: Login"
echo "=========================================="
LOGIN_RESPONSE=$(curl -s -X POST "${BACKEND_URL}/api/auth/login" \
    -H "Content-Type: application/x-www-form-urlencoded" \
    -d "username=${EMAIL}&password=${PASSWORD}")

TOKEN=$(echo "$LOGIN_RESPONSE" | grep -o '"access_token":"[^"]*' | cut -d'"' -f4)

if [ -z "$TOKEN" ]; then
    echo "❌ Login failed"
    echo "Response: $LOGIN_RESPONSE"
    exit 1
fi

echo "✅ Login successful"
echo "Token: ${TOKEN:0:20}..."
echo ""

# Get user info
echo "Getting user info..."
USER_INFO=$(curl -s -X GET "${BACKEND_URL}/api/auth/me" \
    -H "Authorization: Bearer ${TOKEN}")
echo "User: $(echo $USER_INFO | grep -o '"email":"[^"]*' | cut -d'"' -f4)"

# Get tenant
TENANT_ID=$(echo "$USER_INFO" | grep -o '"tenant_id":[0-9]*' | cut -d':' -f2)
echo "Tenant ID: $TENANT_ID"
echo ""

# Get projects
echo "Getting projects..."
PROJECTS=$(curl -s -X GET "${BACKEND_URL}/api/tenants/${TENANT_ID}/projects" \
    -H "Authorization: Bearer ${TOKEN}")
PROJECT_ID=$(echo "$PROJECTS" | grep -o '"id":[0-9]*' | head -1 | cut -d':' -f2)
echo "Project ID: $PROJECT_ID"
echo ""

# Test 2: Chat with citation
echo "=========================================="
echo "Test 2: Chat with Citations"
echo "=========================================="
echo "Sending question about payment gateway issues..."

CHAT_REQUEST='{
  "message": "What are the known issues with the payment gateway?",
  "tenant_id": '${TENANT_ID}',
  "project_id": '${PROJECT_ID}'
}'

CHAT_RESPONSE=$(curl -s -X POST "${BACKEND_URL}/api/chat" \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Content-Type: application/json" \
    -d "$CHAT_REQUEST")

echo "Response preview:"
echo "$CHAT_RESPONSE" | head -50
echo ""

# Check for confidence in response
if echo "$CHAT_RESPONSE" | grep -q "confidence"; then
    echo "✅ Found 'confidence' in SSE stream"
    CONFIDENCE=$(echo "$CHAT_RESPONSE" | grep -o '"confidence":[0-9.]*' | head -1 | cut -d':' -f2)
    echo "Confidence: $CONFIDENCE"
else
    echo "⚠️  'confidence' not found in response"
fi
echo ""

# Check for node_timings
if echo "$CHAT_RESPONSE" | grep -q "node_timings"; then
    echo "✅ Found 'node_timings' in SSE stream"
else
    echo "⚠️  'node_timings' not found in response"
fi
echo ""

# Check for citations
if echo "$CHAT_RESPONSE" | grep -q "citations\|sources"; then
    echo "✅ Found citations/sources in response"
    NUM_CITATIONS=$(echo "$CHAT_RESPONSE" | grep -o '"source_name"' | wc -l)
    echo "Number of citations: $NUM_CITATIONS"
else
    echo "⚠️  No citations found in response"
fi
echo ""

# Test 3: Clarification
echo "=========================================="
echo "Test 3: Clarification Request"
echo "=========================================="
echo "Sending ambiguous message: 'hi'"

CHAT_REQUEST='{
  "message": "hi",
  "tenant_id": '${TENANT_ID}',
  "project_id": '${PROJECT_ID}'
}'

CHAT_RESPONSE=$(curl -s -X POST "${BACKEND_URL}/api/chat" \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Content-Type: application/json" \
    -d "$CHAT_REQUEST")

if echo "$CHAT_RESPONSE" | grep -qi "clarify\|specific\|help you"; then
    echo "✅ Received clarification request"
else
    echo "⚠️  Did not detect clarification pattern"
fi
echo ""

# Test 4: Insufficient evidence
echo "=========================================="
echo "Test 4: Insufficient Evidence"
echo "=========================================="
echo "Asking out-of-domain question: chocolate cake recipe"

CHAT_REQUEST='{
  "message": "What is the recipe for chocolate cake?",
  "tenant_id": '${TENANT_ID}',
  "project_id": '${PROJECT_ID}'
}'

CHAT_RESPONSE=$(curl -s -X POST "${BACKEND_URL}/api/chat" \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Content-Type: application/json" \
    -d "$CHAT_REQUEST")

if echo "$CHAT_RESPONSE" | grep -qi "don't have\|no information\|not found\|cannot find"; then
    echo "✅ Got 'insufficient information' response"
else
    echo "⚠️  Did not get clear insufficient evidence message"
fi

# Check for 0 citations
NUM_CITATIONS=$(echo "$CHAT_RESPONSE" | grep -o '"source_name"' | wc -l)
if [ "$NUM_CITATIONS" -eq 0 ]; then
    echo "✅ No citations as expected (0 sources)"
else
    echo "⚠️  Found $NUM_CITATIONS citations (expected 0)"
fi
echo ""

echo "=========================================="
echo "Test Complete"
echo "=========================================="
echo ""
echo "Note: For visual testing (confidence badge in UI),"
echo "please open http://localhost:3000 in a browser and:"
echo "1. Login with ${EMAIL} / ${PASSWORD}"
echo "2. Ask a question and look for colored confidence badge"
echo "   (green/yellow/red) next to 'Sources' label"
echo ""
