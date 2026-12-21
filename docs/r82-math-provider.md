# Math X r82: installed compute provider candidate

This is the first vertical slice of the single X/A/B provider lane. It exposes
existing market batch, observation bootstrap, POC policies (SUM/MAX/reject,
first-seen/default/close ties), and binary64 timeframe levels; no duplicated
kernel, scheduler, research publication/read, geometry, paper or strategy RPC.
The latter capabilities remain unadvertised pending their existing owners.
Do not cut over Grid or Terminan until exact installed transport and capability
parity pass. Proposed service path names below are implemented by this candidate,
not deployed endpoints.

Run in an isolated installed Math wheel using its own Python 3.13:
```
python -I -m math_backtest.provider --bind 127.0.0.1 --port 8765 \
  --build-id <exact-40-hex-release-commit> --compute-token-file <private-file> \
  --allow-cleartext-loopback
```
For remote binding, omit the cleartext flag and supply --tls-cert and --tls-key.
Client must validate certificate, configured service identity and artifact digest
independently; the configured build-id in a response is not cryptographic
attestation. UNI provisions private token/cert/key, secret file ACL and network
policy. Token is ASCII 32..256 characters from A-Z a-z 0-9 . _ ~ -, compute scope
only. A single token is not per-consumer authorization; production caller
identity/rotation policy is still open. No default credential.

POST application/json, Authorization: Bearer <compute token>, exact Content-Length,
no transfer/content encoding. Paths /math/v1/capabilities ({}), /math/v1/compute
(existing math.market.compute.v1), /math/v1/observation-bootstrap (existing
math.observation.bootstrap.request.v1), /math/v1/profile-poc and /math/v1/levels.
New requests have execution_authority=false and source
{snapshot_sha256,as_of_ms,units:{price:"quote/base",volume:"base"}}.
Profile schema math.profile.poc.request.v1: profile [{price,volume}] decimal
strings, close null or decimal string, tie_policy default|first_seen,
duplicate_policy sum|max|reject. Levels schema math.market.levels.request.v1:
candles [{t,h,l,complete}], timeframe, tick_size, max_levels; source.as_of_ms is
the closed clock. Exact duplicate timestamps refused; no implicit completion.
All caller source assertions remain unattested. Response wraps result in
math.provider.response.v1 with protocol, configured build_id, operation,
raw request_sha256, correlation_id. Existing batch canonical digest remains in
nested result. Error schema math.provider.error.v1 with code/correlation_id.
Unavailable research is unadvertised (404), not a successful empty result.

One active serial request, queue 8, raw body cap 1 MiB (route-specific lower
limits), strict JSON, depth/node cap, finite output, response cap 1 MiB,
10-second request watchdog and subprocess deadline with kill/wait. The
subprocess uses the installed interpreter with -I, fixed module/route, no
provider credential in its environment. This is a conservative initial
transport, not a production throughput or hard OS resource guarantee.
TLS handshake has socket timeout; full connection+queue latency, slow-client
adversarial load, process creation and physical CPU/RSS/disk envelopes remain
to be qualified. No deployed URL, no original data, no production execution.

Existing SDK vector tests from X r81 plus test_x82_provider.py cover
source/installed pure DTO and loopback HTTP. CI run in isolated installed
interpreter exercises production worker; source mode explicitly uses source
child. Real remote TLS/auth, no-peer boot, load/deadline and client parity
remain release gates. O/P terminal receipt contract must precede research read;
A/B/D/I/J and C/K/W existing capability owners must approve further DTOs.
