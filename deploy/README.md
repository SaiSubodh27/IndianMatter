# Local Docker deployment

Docker Desktop with the WSL 2 Linux engine is required on Windows. The current workstation has WSL but no Docker CLI or engine installed. Install and start Docker Desktop, then confirm that `docker version` shows a server.

## Start

Run these commands from the repository root.

```powershell
docker compose --env-file .env.docker -f compose.yaml config --quiet
docker compose --env-file .env.docker -f compose.yaml up --build -d
docker compose --env-file .env.docker -f compose.yaml ps
```

Open http://localhost:8080. The frontend proxies application requests to the internal backend. Only the frontend port is published, on the loopback interface.

The ignored `.env.docker` file contains local credentials and the host path to the IonCast artifacts. Keep it out of Git and rotate credentials previously shared in chat. The model directory and project model source are mounted read-only. Optional native model runtimes and checkpoints require separate provisioning.

Stop the existing local backend before starting the container. Both use the configured database, and startup recovery can mark unfinished jobs as failed. Preserve active jobs before switching.

Google sign-in requires the OAuth client to authorize `http://localhost:8080/api/auth/google/callback`. Configure this in Google Cloud if it is not already registered. For public deployment, configure HTTPS, the public origin and callback, a secret manager, and appropriate network access.

## Inspect and stop

```powershell
docker compose --env-file .env.docker -f compose.yaml logs --tail 100
docker compose --env-file .env.docker -f compose.yaml down
```

The Compose configuration has been parsed locally. Image builds, container health, OAuth and live model inference still need verification with a running Docker engine.
