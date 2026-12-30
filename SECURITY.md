# Security

**Report a problem privately:** [open a security advisory](https://github.com/PirouzSR/blender-render-worker/security/advisories/new).
Please do not use a public issue. Describe the version, what an attacker can do and how to repeat it. This is a
project of one person, so there is no promised response time.

Only the newest release gets fixes.

## What the worker protects, and what it does not

- The API is made for a private network. It speaks plain HTTP and has one token for everybody. Do not make it
  reachable from the internet.
- Briefs count as untrusted. A brief that runs code, or reads or writes a file outside its own job folder, is a
  security problem.
- The approval is a statement of the client, not a proof. Whoever writes the field `approval` can approve a brief;
  [the API guide](docs/API.md#approval) says how to keep that in the hands of a person.
- Whoever has the token can fill the queue and use computing time. That is a known limit, not a flaw.

The [architecture](docs/ARCHITECTURE.md#security) explains the measures and the remaining risks.
