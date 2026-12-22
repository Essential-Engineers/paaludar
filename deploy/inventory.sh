#!/usr/bin/env bash
# Read-only look at the server before any change: what runs, from which files, on which volumes.
# Prints the NAMES of settings, never their values. Safe to paste back to the team.
set -uo pipefail
say() { printf '\n== %s\n' "$*"; }
say "host"; uname -r; uptime; free -m; df -h / /var/lib/docker 2>/dev/null
say "compose projects"; docker compose ls -a
say "containers"; docker ps -a --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}'
for c in $(docker ps -aq); do
  say "$(docker inspect --format '{{.Name}}  image {{.Image}}  restarts {{.RestartCount}}' "$c")"
  docker inspect --format 'project {{index .Config.Labels "com.docker.compose.project"}}  files {{index .Config.Labels "com.docker.compose.project.config_files"}}
mounts {{range .Mounts}}{{.Type}}:{{if .Name}}{{.Name}}{{else}}{{.Source}}{{end}}->{{.Destination}} {{end}}
networks {{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$c"
  printf 'settings '; docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$c" | cut -d= -f1 | sort | tr '\n' ' '; echo
  docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$c" | grep -E '^(PAALUDAR_ENV|PAALUDAR_DEMO|COOKIE_SECURE|API_DOCS|TZ)=' || true
done
say "volumes"; docker volume ls
say "databases and roles"
for c in $(docker ps -q); do
  docker inspect --format '{{.Config.Image}}' "$c" | grep -q postgres || continue
  docker exec "$c" sh -c 'psql -U "${POSTGRES_USER:-postgres}" -d "${POSTGRES_DB:-postgres}" -c "\l" -c "\du" -c "SELECT tablename, tableowner FROM pg_tables WHERE schemaname = '"'public'"'"'
done
say "memory now"; docker stats --no-stream
say "listening"; ss -ltnH | awk '{print $4}' | sort -u
say "caddy"; command -v caddy && caddy version; systemctl is-active caddy 2>/dev/null; ls -l /etc/caddy 2>/dev/null
say "source"; git -C /opt/paaludar log -1 --oneline 2>/dev/null; ls -la /opt/paaludar
exit 0
