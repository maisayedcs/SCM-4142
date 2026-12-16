# SCM-4142: Event booking microservices

| Item | Value |
|---|---|
| Assignment number (N) | 4142 |
| Project | Events: Booking / Ticket capacity |
| Business rule limit | at most 3 seats per booking |
| Initial capacities | `4142-R1` = 4162, `4142-R2` = 4167, `4142-R3` = 4172 |
| Namespace | `scm-4142` |
| Images | `scm-4142-booking`, `scm-4142-capacity` |

## Architecture
```
client -- REST / SOAP / WebSocket --> Service A (booking, :8000) -- gRPC --> Service B (capacity, :50051)
```
Service A owns bookings. Service B owns capacity; all four interfaces use that one copy of the data.
Storage is in memory, with one replica of each service.

## Stack and versions
Python 3.13 (the free equivalent stack allowed by the brief). FastAPI provides REST, OpenAPI and WebSocket,
grpcio provides gRPC, and the SOAP 1.1 endpoint is written against a hand-written WSDL.
Exact library versions are in `requirements.txt` and `requirements-dev.txt`.
Tools needed: Git, Docker, kind, kubectl.

## Setup
Windows PowerShell:
```powershell
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
$env:JWT_SECRET = python -c "import secrets; print(secrets.token_hex(32))"
```
Linux / macOS:
```bash
python3.13 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
export JWT_SECRET=$(python -c "import secrets; print(secrets.token_hex(32))")
```
Generate the gRPC stubs (already committed; repeat after editing the `.proto`):
```
python -m grpc_tools.protoc -Iproto --python_out=generated --pyi_out=generated --grpc_python_out=generated proto/capacity.proto
```

## Run locally
Terminal 1: `python -m capacity_service.server`
Terminal 2: `python -m uvicorn booking_service.app:app --port 8000` (with `JWT_SECRET` set)

- Swagger UI: http://localhost:8000/docs (Authorize with a token). Exported file: `contracts/openapi.json`
- WSDL: http://localhost:8000/soap?wsdl

`JWT_SECRET` must be the same in the terminal that runs Service A and the one that creates tokens.

## Tokens
```
python scripts/generate_token.py user
python scripts/generate_token.py admin
```
Issuer `scm-4142-auth`, audience `scm-4142-api`, HS256, one hour by default.

## Clients
```
python clients/soap_client.py 4142-R1
python clients/soap_client.py invalid        # SOAP Fault
curl -H "Content-Type: text/xml" --data-binary @clients/soap-request.xml http://localhost:8000/soap
```
WebSocket (set the `TOKEN` environment variable first), then create a booking in another terminal:
```
python clients/ws_client.py 4142-R1
```

## API summary
| Method | Path | Role |
|---|---|---|
| POST | `/bookings` | any valid token |
| GET | `/bookings/{id}` | any valid token |
| PUT | `/bookings/{id}` | admin |
| DELETE | `/bookings/{id}` (cancel and release) | admin |
| POST | `/admin/reset` (restore initial data) | admin |

Status codes: 201, 200, 401, 403, 404, 409 (no capacity / cancelled), 422 (validation or seat limit),
503 (gRPC unavailable).

## Tests
```
python -m pytest -v
```
Covers CRUD, the seat limit boundaries, insufficient capacity, duplicate release, gRPC failure,
SOAP response and Fault, WebSocket events, rejected tokens, role restrictions and unchanged state.

## Build and deploy
Commit first, start Docker, keep port 8000 free, then:
```
python scripts/pipeline.py
```
It exports the commit, runs the tests, builds both images, runs both containers, creates the kind cluster
if needed, loads the images, creates the Secret, deploys, tests through port-forwarding and replaces a pod.
It stops on the first failure. The log is written to `evidence/pipeline-<commit>.log`.

Manual port-forwarding (REST, SOAP and WebSocket stay internal as ClusterIP services):
```
kubectl --context kind-scm-4142 -n scm-4142 port-forward service/booking 8000:8000
```
The pipeline's `JWT_SECRET` is the one stored in the cluster, so create tokens in the same terminal.

## Security notes
HTTP, ws and h2c are used only in an isolated local development environment. Do not expose these services
publicly. SOAP and gRPC have no authentication and must stay internal. No secrets are stored in Git.

## Limitations
- Data is lost when a pod restarts. Replacing only one service leaves the two out of step; call
  `POST /admin/reset` afterwards.
- If Service B times out, Service A attempts to undo the change. This is best effort, not a distributed
  transaction.

## Sources of external code
- Libraries listed in the requirements files, used through their public APIs.
- Code and documentation were prepared with the help of an AI assistant (Claude, Anthropic).
