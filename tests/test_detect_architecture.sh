#!/bin/bash
# Tests for detect_architecture.sh
# Usage: bash tests/test_detect_architecture.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DETECT="${SCRIPT_DIR}/scripts/detect_architecture.sh"
PASS=0
FAIL=0
TOTAL=0

# Colors
GREEN='\033[0;32m'
RED='\033[0;31m'
NC='\033[0m'

assert_json_field() {
    local json="$1"
    local field="$2"
    local expected="$3"
    local test_name="$4"
    TOTAL=$((TOTAL + 1))

    local actual
    actual=$(printf '%s\n' "$json" | jq -r ".$field")
    actual=${actual%$'\r'}  # Native Windows jq emits CRLF under Git Bash.

    if [ "$actual" = "$expected" ]; then
        echo -e "  ${GREEN}PASS${NC} $test_name ($field = $expected)"
        PASS=$((PASS + 1))
    else
        echo -e "  ${RED}FAIL${NC} $test_name ($field: expected '$expected', got '$actual')"
        FAIL=$((FAIL + 1))
    fi
}

assert_report() {
    local json="$1" predicate="$2" name="$3"
    TOTAL=$((TOTAL + 1))
    if printf '%s\n' "$json" | jq -se "length == 1 and (.[0] | ($predicate))" >/dev/null; then
        echo "  PASS $name"
        PASS=$((PASS + 1))
    else
        echo "  FAIL $name"
        FAIL=$((FAIL + 1))
    fi
}

fixture_root=$(cd "${TMPDIR:-/tmp}" && pwd -P)
setup_repo() {
    mktemp -d "$fixture_root/detect.XXXXXXXX"
}

teardown_repo() {
    local dir
    dir=$(cd "$1" && pwd -P)
    [[ $dir == "$fixture_root"/detect.???????? ]] || return 1
    rm -rf -- "$dir"
}

# ─── Test: Next.js full-stack (package.json with next) ───

echo "Test: Next.js full-stack detection"
repo=$(setup_repo)
cat > "$repo/package.json" <<'EOF'
{
  "dependencies": {
    "next": "14.0.0",
    "react": "18.0.0",
    "@prisma/client": "5.0.0"
  }
}
EOF
mkdir -p "$repo/prisma"
touch "$repo/next.config.js"

result=$(bash "$DETECT" "$repo")
assert_json_field "$result" "architecture" "nextjs-fullstack" "Next.js full-stack"
assert_json_field "$result" "framework" "nextjs" "Framework is nextjs"
assert_json_field "$result" "hasNextjs" "true" "hasNextjs flag"
assert_json_field "$result" "hasPrisma" "true" "Prisma detected"
assert_json_field "$result" "dbType" "postgresql" "DB type is postgresql"
assert_json_field "$result" "hasSeparateBackend" "false" "No separate backend"
teardown_repo "$repo"

# ─── Test: Separate frontend/backend (Python backend) ───

echo ""
echo "Test: Separate frontend/backend (Python)"
repo=$(setup_repo)
cat > "$repo/package.json" <<'EOF'
{
  "dependencies": {
    "next": "14.0.0",
    "react": "18.0.0"
  }
}
EOF
touch "$repo/next.config.js"
touch "$repo/requirements.txt"

result=$(bash "$DETECT" "$repo")
assert_json_field "$result" "architecture" "separate-frontend-backend" "Separate architecture"
assert_json_field "$result" "hasNextjs" "true" "Has Next.js frontend"
assert_json_field "$result" "hasSeparateBackend" "true" "Has separate backend"
assert_json_field "$result" "backendType" "python" "Backend type is python"
teardown_repo "$repo"

# ─── Test: Separate frontend/backend (Go backend) ───

echo ""
echo "Test: Separate frontend/backend (Go)"
repo=$(setup_repo)
cat > "$repo/package.json" <<'EOF'
{
  "dependencies": {
    "next": "14.0.0",
    "react": "18.0.0"
  }
}
EOF
touch "$repo/next.config.js"
cat > "$repo/go.mod" <<'EOF'
module myapp
go 1.21
EOF

result=$(bash "$DETECT" "$repo")
assert_json_field "$result" "architecture" "separate-frontend-backend" "Separate architecture"
assert_json_field "$result" "backendType" "go" "Backend type is go"
teardown_repo "$repo"

# ─── Test: Express backend without Next.js ───

echo ""
echo "Test: Express backend (no Next.js)"
repo=$(setup_repo)
cat > "$repo/package.json" <<'EOF'
{
  "dependencies": {
    "express": "4.18.0",
    "ioredis": "5.0.0"
  }
}
EOF

result=$(bash "$DETECT" "$repo")
assert_json_field "$result" "architecture" "separate-frontend-backend" "Separate architecture"
assert_json_field "$result" "backendType" "node" "Backend type is node"
assert_json_field "$result" "hasRedisDeps" "true" "Redis deps detected"
teardown_repo "$repo"

# ─── Test: Drizzle ORM detection ───

echo ""
echo "Test: Drizzle ORM detection"
repo=$(setup_repo)
cat > "$repo/package.json" <<'EOF'
{
  "dependencies": {
    "next": "14.0.0",
    "react": "18.0.0",
    "drizzle-orm": "0.30.0"
  },
  "devDependencies": {
    "drizzle-kit": "0.20.0"
  }
}
EOF
touch "$repo/next.config.mjs"
touch "$repo/drizzle.config.ts"

result=$(bash "$DETECT" "$repo")
assert_json_field "$result" "hasDrizzle" "true" "Drizzle detected"
assert_json_field "$result" "dbType" "postgresql" "DB type from Drizzle"
teardown_repo "$repo"

# ─── Test: Monorepo detection ───

echo ""
echo "Test: Monorepo detection (turbo)"
repo=$(setup_repo)
cat > "$repo/package.json" <<'EOF'
{
  "dependencies": {
    "next": "14.0.0"
  }
}
EOF
touch "$repo/next.config.js"
echo '{}' > "$repo/turbo.json"

result=$(bash "$DETECT" "$repo")
assert_json_field "$result" "isMonorepo" "true" "Monorepo flag set"
teardown_repo "$repo"

# ─── Test: Dockerfile detection ───

echo ""
echo "Test: Dockerfile detection"
repo=$(setup_repo)
cat > "$repo/package.json" <<'EOF'
{
  "dependencies": {
    "next": "14.0.0"
  }
}
EOF
touch "$repo/next.config.js"
touch "$repo/Dockerfile"

result=$(bash "$DETECT" "$repo")
assert_json_field "$result" "hasDockerfile" "true" "Dockerfile detected"
teardown_repo "$repo"

# ─── Test: .env.example hints ───

echo ""
echo "Test: .env.example env var hints"
repo=$(setup_repo)
cat > "$repo/package.json" <<'EOF'
{
  "dependencies": {
    "next": "14.0.0"
  }
}
EOF
touch "$repo/next.config.js"
cat > "$repo/.env.example" <<'EOF'
DATABASE_URL=postgresql://localhost:5432/mydb
REDIS_URL=redis://localhost:6379
STRIPE_SECRET_KEY=sk_test_xxx
EOF

result=$(bash "$DETECT" "$repo")
assert_json_field "$result" "dbType" "postgresql" "DB type from .env.example"
assert_json_field "$result" "hasRedisDeps" "true" "Redis from .env.example"
teardown_repo "$repo"

# ─── Test: Empty directory ───

echo ""
echo "Test: Empty directory (unknown architecture)"
repo=$(setup_repo)

result=$(bash "$DETECT" "$repo")
assert_json_field "$result" "architecture" "unknown" "Unknown architecture"
assert_json_field "$result" "hasNextjs" "false" "No Next.js"
assert_json_field "$result" "hasSeparateBackend" "false" "No backend"
assert_report "$result" '.envHints == []' "No phantom hint without an example file"
teardown_repo "$repo"

# ─── Mixed projects and precedence ───

echo "Test: Mixed signals"
repo=$(setup_repo)
touch "$repo/pyproject.toml" "$repo/go.mod" "$repo/Cargo.toml"
touch "$repo/railway.toml" "$repo/docker-compose.yaml" "$repo/nx.json"
cat > "$repo/package.json" <<'EOF'
{
  "dependencies": {"react":"1","koa":"1","mongodb":"1","@upstash/redis":"1"},
  "devDependencies": {"next":"1","@prisma/client":"1","drizzle-orm":"1"}
}
EOF
result=$(bash "$DETECT" "$repo")
assert_report "$result" '
    .hasNextjs and .framework == "nextjs" and .backendType == "rust" and
    .hasSeparateBackend and .architecture == "separate-frontend-backend" and
    .hasDockerfile and .hasRailwayToml and .isMonorepo and
    .hasPrisma and .hasDrizzle and .dbType == "mongodb" and .hasRedisDeps
' "Next suppresses Node, Rust wins over Go and Python, Mongo wins over ORM hints"

cat > "$repo/package.json" <<'EOF'
{"dependencies":{"vue":"1","svelte":"1","hono":"1"},"devDependencies":{"react":"1"}}
EOF
result=$(bash "$DETECT" "$repo")
assert_report "$result" '.framework == "react" and .backendType == "node"' \
    "React wins over Vue and Svelte, Node wins without Next"
teardown_repo "$repo"

echo "Test: Example assignment names and dependency scope"
repo=$(setup_repo)
cat > "$repo/package.json" <<'EOF'
{"devDependencies":{"vue":"1","express":"1","redis":"1","mongoose":"1"}}
EOF
printf '%s\n' 'DATABASE_URL=' 'REDIS_URL=' > "$repo/.env.local.example"
printf '%s\r\n' '# DATABASE_URL=' '  # REDIS_URL=' 'not an assignment' '' \
    '  export FIRST =ignored=REDIS_URL' 'PREFIX_DATABASE_URL=' 'FIRST=again' > "$repo/.env.example"
printf '%s' 'LAST=ignored' >> "$repo/.env.example"
result=$(bash "$DETECT" "$repo")
assert_report "$result" '
    .framework == "vue" and .backendType == "" and .hasSeparateBackend == false and
    .dbType == "" and .hasRedisDeps == false and
    .envHints == ["FIRST","PREFIX_DATABASE_URL","FIRST","LAST"]
' "Only exact keys count, with CRLF, duplicates, export and no final newline"
rm -- "$repo/.env.example"
result=$(bash "$DETECT" "$repo")
assert_report "$result" '
    .dbType == "postgresql" and .hasRedisDeps and .envHints == ["DATABASE_URL","REDIS_URL"]
' "Local example is the fallback"
teardown_repo "$repo"

echo "Test: Missing or malformed dependency maps"
repo=$(setup_repo)
mkdir "$repo/api" "$repo/next.config.js" "$repo/drizzle.config.js"
printf '%s\n' '{"dependencies":[],"devDependencies":{"svelte":"1"}}' > "$repo/package.json"
result=$(bash "$DETECT" "$repo")
assert_report "$result" '
    .framework == "svelte" and .hasSeparateBackend and .backendType == "" and
    .hasNextjs == false and .hasDrizzle == false
' "Ignore directories named like config files and non-object dependency maps"
touch "$repo/next.config.mjs" "$repo/drizzle.config.ts"
printf '%s' '{"dependencies":' > "$repo/package.json"
result=$(bash "$DETECT" "$repo")
assert_report "$result" '.hasNextjs and .hasDrizzle and .hasSeparateBackend' \
    "Malformed manifest preserves file signals"
teardown_repo "$repo"

echo "Test: Large manifest and example file"
repo=$(setup_repo)
jq -n '{dependencies: (reduce range(10000) as $i ({}; .["pkg-\($i)"] = "1")
                      + {"fastify":"1","bullmq":"1","drizzle-orm":"1"})}' > "$repo/package.json"
printf 'OPTION_%s=placeholder\n' {1..1024} > "$repo/.env.example"
# Instrument only the detector. Count work instead of imposing a timing limit.
result=$(
    log="$repo/calls"
    export log
    jq() { echo jq >> "$log"; command jq "$@"; }
    cut() { echo cut >> "$log"; return 1; }
    xargs() { echo xargs >> "$log"; return 1; }
    export -f jq cut xargs
    bash "$DETECT" "$repo"
)
assert_report "$result" '
    .backendType == "node" and .hasRedisDeps and .hasDrizzle and
    .envHints == [range(1;1025) | "OPTION_\(.)"]
' "All 1,024 keys and late dependencies detected"
if [[ $(< "$repo/calls") != jq ]]; then
    echo "FAIL expected one jq invocation and no per-line cut or xargs"
    exit 1
fi
teardown_repo "$repo"

# ─── Test: Invalid directory ───

echo ""
echo "Test: Invalid directory"
repo=$(setup_repo)
if result=$(bash "$DETECT" "$repo/missing \"quoted\" path"); then
    echo "FAIL missing directory returned success"
    exit 1
fi
assert_report "$result" '.error | contains("missing \"quoted\" path")' "Valid JSON error for missing directory"
teardown_repo "$repo"

# ─── Summary ───

echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo -e "Results: ${GREEN}${PASS} passed${NC}, ${RED}${FAIL} failed${NC}, ${TOTAL} total"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

if [ "$FAIL" -gt 0 ]; then
    exit 1
fi
