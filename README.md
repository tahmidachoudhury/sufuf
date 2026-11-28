# Sufuf

**TL;DR:** A camera counts people going into and out of a masjid and publishes live occupancy through a simple API, so worshippers can tell before they arrive whether a masjid is full for Jumu'ah or Taraweeh. Built for the Masjid Expo hackathon.

## The problem

In Muslim-dense areas, masajid overflow at Jumu'ah and Taraweeh. People turn up to find the prayer hall full or the car park jammed, with no way of knowing whether the masjid down the road has space.

## The idea

A camera at the entrance runs an OpenCV engine that detects people crossing the doorway and posts entry and exit events to a REST API. The API keeps a live occupancy count. A masjid can embed that count on its website or wire it to alerts that notify people when it is close to capacity.

Beyond crowding, the same data can help a masjid:

- plan heating and electricity around actual attendance
- compare footfall with donations and time fundraising appeals to the busiest prayers

Masjid al-Haram already does a version of this at scale. Sufuf aims to be cheap enough for a local masjid.

## Roadmap

Work runs in five phases, tracked as GitHub issues and on the project board:

1. Technical decisions (ADRs): the vision stack and the API backend
2. API: a simple REST service for occupancy events and reads, plus a hosting decision
3. Vision engine: detect people and the doorway reference line, count crossings, POST to the API
4. Deploy: hosted end to end, with a phone camera as the demo input
5. Slides and research (runs in parallel, not blocked)

## Running the API

From the repository root, with Python 3.11. On macOS or Linux:

```bash
pip install -r api/requirements.txt -r api/requirements-dev.txt
SUFUF_CAMERA_KEY=dev-camera SUFUF_ADMIN_KEY=dev-admin uvicorn api.app:app --reload
```

On Windows (PowerShell):

```powershell
pip install -r api/requirements.txt -r api/requirements-dev.txt
$env:SUFUF_CAMERA_KEY = "dev-camera"; $env:SUFUF_ADMIN_KEY = "dev-admin"; uvicorn api.app:app --reload
```

It serves on http://localhost:8000 (interactive docs at `/docs`). If the keys are not set, the server says so when it starts and every write is refused. Run the tests with `python -m pytest api`. The contract, and how the engine plugs in, is in [docs/api.md](docs/api.md).

With Docker, from the repository root:

```bash
docker build -f api/Dockerfile -t sufuf-api .
docker run -p 8000:8000 -e SUFUF_CAMERA_KEY=dev-camera -e SUFUF_ADMIN_KEY=dev-admin -v sufuf-data:/data sufuf-api
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). In short: branch off `main`, open a pull request, never push to `main` directly.
