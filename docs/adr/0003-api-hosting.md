# 0003: API hosting

- Status: proposed
- Date: 2026-11-28

## Context

During development everyone runs the API on their own laptop. For the demo on Sunday, a phone (the camera) and the audience (the status page) must reach it over HTTPS: browsers only allow camera access on HTTPS pages, which matters if the phone camera runs in a browser (#19). The demo must not stall on a cold start, it should cost nothing over the weekend, and the keys must stay out of the repository.

## Options considered

- **Localhost plus a tunnel (Cloudflare quick tunnel or ngrok).** Free, HTTPS out of the box, ready in a minute, no cold start because the laptop is always on, and SQLite stays on the laptop's disk. It depends on the laptop and the venue Wi-Fi; a phone hotspot is the fallback. The tunnel address changes each time it is started.
- **A managed platform (Render, Railway, Fly.io).** HTTPS and deploys from a git push. Free tiers can sleep and take tens of seconds to wake up, which could stall the live demo, and SQLite needs a persistent disk, which free tiers may not give.
- **A small cloud VM.** Full control and a fixed address, but the most setup, and it needs someone to manage a server and its certificate during the hackathon.

## Decision

For the demo: the API runs on the demo laptop and is exposed with a Cloudflare quick tunnel, with a phone hotspot as the network fallback. A managed platform is the backup if the venue network blocks the tunnel, and the obvious next step after the hackathon.

Local development is described in the README (commands for macOS, Linux and Windows).

For the demo, never expose the server with the development keys: anyone who has read this repository could reset the counts. Use fresh random keys, kept out of the repository and out of the chat. Start from a new database (move `sufuf.db` aside), so ids from rehearsals cannot be taken for duplicates. The server, the tunnel and the engine each keep a terminal busy, so open four.

Terminal 1, the API (PowerShell):

```powershell
$env:SUFUF_CAMERA_KEY = python -c "import secrets; print(secrets.token_urlsafe(24))"
$env:SUFUF_ADMIN_KEY = python -c "import secrets; print(secrets.token_urlsafe(24))"
echo "camera key: $env:SUFUF_CAMERA_KEY"
echo "admin key: $env:SUFUF_ADMIN_KEY"
uvicorn api.app:app
```

The same on macOS or Linux:

```bash
export SUFUF_CAMERA_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(24))")
export SUFUF_ADMIN_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(24))")
echo "camera key: $SUFUF_CAMERA_KEY"
echo "admin key: $SUFUF_ADMIN_KEY"
uvicorn api.app:app
```

Terminal 2, the tunnel:

```bash
cloudflared tunnel --url http://localhost:8000
```

The tunnel prints an HTTPS address to give to the status page. The engine runs on this laptop and posts to `http://localhost:8000`, so it does not need the tunnel, and the phone only streams its camera to the engine on the local network (#19): it never talks to the API. Venue Wi-Fi often keeps devices from reaching each other, so join the laptop to the phone's own hotspot. Only the engine gets the camera key. The admin key stays on this laptop: never project terminal 1.

Terminal 3, create the masjid before the demo, pasting the admin key printed in terminal 1 (PowerShell):

```powershell
$admin = "<admin key from terminal 1>"
Invoke-RestMethod -Method Put -Uri http://localhost:8000/api/v1/masjids/east-london -Headers @{ "X-API-Key" = $admin } -ContentType "application/json" -Body '{"name": "East London Masjid", "capacity": 600}'
```

The same on macOS or Linux:

```bash
curl -X PUT http://localhost:8000/api/v1/masjids/east-london -H "X-API-Key: <admin key from terminal 1>" -H "Content-Type: application/json" -d '{"name": "East London Masjid", "capacity": 600}'
```

The same terminal resets the count between rehearsals (`POST .../reset` with the admin key). The interactive page at http://localhost:8000/docs can do both too.

Terminal 4, the engine. First point `source` in `engine/config.yaml` at the phone's stream, for example `http://192.168.43.1:8080/video` from an IP camera app (the default `0` is the laptop's own webcam), and draw the doorway line once at the door with `python -m engine --calibrate`. Then start it, typing the camera key printed in terminal 1 at the prompt, so it stays out of the shell history. The engine reads it from `SUFUF_API_KEY` (PowerShell):

```powershell
$env:SUFUF_API_KEY = Read-Host "Camera key"
python -m engine --config engine/config.yaml --debug
```

The same on macOS or Linux:

```bash
read -rsp "Camera key: " SUFUF_API_KEY && export SUFUF_API_KEY
python -m engine --config engine/config.yaml --debug
```

`--debug` opens the window that can be projected: it shows the doorway line, the counts and each person as a silhouette, never the camera image.

## Consequences

- No account, no cost, no cold start during the demo.
- The tunnel address changes on every start, so the phone and the status page must be pointed at the new one before the demo (part of the rehearsal in #21).
- The keys live in the laptop's environment, never in the repository.
- After the hackathon, a masjid pilot needs a permanent host with a fixed address and a persistent disk.
