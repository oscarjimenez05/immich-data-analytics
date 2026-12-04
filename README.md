# Quickstart & Configuration

1. Copy the sample environment file and fill with real credentials.
```bash
   cp .env.example .env
```
2. Run target database container (from project root). Then run ddl file.
```bash
  docker compose up -d
```

```powershell
   Get-Content src\schema\tables.ddl | docker exec -i immich_course_db psql -U course_admin -d immich_analytics
```

3. Back up target database.
```powershell
New-Item -ItemType Directory -Force -Path backups | Out-Null
docker exec immich_course_db pg_dump -U course_admin -d immich_analytics -Fp -f /tmp/immich_analytics.sql
docker cp immich_course_db:/tmp/immich_analytics.sql ".\backups\immich_analytics_backup_$(Get-Date -Format 'yyyyMMdd_HHmmss').sql"
docker exec immich_course_db rm /tmp/immich_analytics.sql
```

4. Run queries.
```powershell
Get-Content .\src\queries\01_inner_circle.sql | docker exec -i immich_course_db psql -U course_admin -d immich_analytics
```

