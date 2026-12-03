# Quickstart & Configuration

1. Copy the sample environment file and fill with real credentials:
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

