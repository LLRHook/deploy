#!/bin/bash
# Usage: bash scripts/detect_architecture.sh [repo_path]
# Report root-level architecture signals as JSON without running project code.

set -euo pipefail

repo_path="${1:-.}"
if [[ $repo_path == - ]]; then repo_path=./-; fi
if ! CDPATH= cd -- "$repo_path" 2>/dev/null; then
    jq -n --arg path "$repo_path" '{error: ("Directory not found: " + $path)}'
    exit 1
fi

# Only inspect known root markers. In particular, never list config directories.
has_file() {
    local file
    for file in "$@"; do
        if [[ -f "$file" ]]; then return 0; fi
    done
    return 1
}

signals=()
has_file turbo.json nx.json pnpm-workspace.yaml lerna.json && signals+=(monorepo)
has_file next.config.* && signals+=(next)
has_file Dockerfile docker-compose.yml docker-compose.yaml && signals+=(docker)
has_file railway.toml && signals+=(railway)
[[ -d backend || -d server || -d api ]] && signals+=(backend)
has_file requirements.txt pyproject.toml Pipfile && signals+=(python)
has_file go.mod && signals+=(go)
has_file Cargo.toml && signals+=(rust)
[[ -d prisma ]] && signals+=(prisma)
has_file drizzle.config.* && signals+=(drizzle)

manifest=(--arg manifest '{}')
if [[ -f package.json && -r package.json ]]; then
    manifest=(--rawfile manifest package.json)
fi

# Stream the first example only. Never source assignments or pass values as arguments.
example=/dev/null
for file in .env.example .env.local.example; do
    if [[ -f "$file" && -r "$file" && ! -L "$file" ]]; then
        example=$file
        break
    fi
done

# Parse the manifest once, even when every dependency probe misses. A malformed
# manifest should not suppress independent filesystem or example-file signals.
jq -Rn "${manifest[@]}" --args '
    def signal($name): $ARGS.positional | index($name) != null;
    def object_or_empty: if type == "object" then . else {} end;

    (try ($manifest | fromjson) catch {} | object_or_empty) as $pkg |
    ($pkg.dependencies | object_or_empty) as $deps |
    ($pkg.devDependencies | object_or_empty) as $dev |
    def uses($name): $deps[$name] // $dev[$name] // false;

    [inputs | capture("^[ \t]*(?:export[ \t]+)?(?<key>[A-Za-z_][A-Za-z0-9_.-]*)[ \t]*=") | .key] as $keys |
    (if signal("next") or uses("next") then "nextjs"
     elif uses("react") then "react"
     elif uses("vue") then "vue"
     elif uses("svelte") then "svelte"
     else "" end) as $framework |
    ($framework == "nextjs") as $next |

    # Node, MongoDB and Redis signals require runtime dependencies.
    (if ($next | not) and ($deps.express or $deps.fastify or $deps.hono or $deps.koa) then "node"
     elif signal("rust") then "rust"
     elif signal("go") then "go"
     elif signal("python") then "python"
     else "" end) as $backend |
    ($backend != "" or signal("backend")) as $separate |
    (signal("prisma") or uses("@prisma/client")) as $prisma |
    (signal("drizzle") or uses("drizzle-orm")) as $drizzle |

    {
        architecture: (if $separate then "separate-frontend-backend"
                       elif $next then "nextjs-fullstack"
                       else "unknown" end),
        framework: $framework,
        hasNextjs: $next,
        hasSeparateBackend: $separate,
        backendType: $backend,
        hasDockerfile: signal("docker"),
        hasRailwayToml: signal("railway"),
        hasPrisma: $prisma,
        hasDrizzle: $drizzle,
        dbType: (if $deps.mongoose or $deps.mongodb then "mongodb"
                 elif $prisma or $drizzle or ($keys | index("DATABASE_URL")) then "postgresql"
                 else "" end),
        hasRedisDeps: ($deps.ioredis or $deps.redis or $deps.bull or $deps.bullmq
                       or $deps["@upstash/redis"] or ($keys | index("REDIS_URL"))),
        isMonorepo: signal("monorepo"),
        envHints: $keys
    }
' "${signals[@]:-}" < "$example"
