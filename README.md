# Huawei Cloud API Gateway (APIG) — Ecommerce Workshop

A hands-on workshop in which you deploy a small synthetic ecommerce backend, publish it through Huawei Cloud **API Gateway (APIG)**, secure it with app credentials and policies, and operate it with logs, metrics and failure drills.

The full lab guide is [`Huawei_Cloud_APIG_Ecommerce_Workshop_Runbook.md`](Huawei_Cloud_APIG_Ecommerce_Workshop_Runbook.md). Reference outputs from a verified end-to-end run are in [`workshop_results.md`](workshop_results.md).

## What you build

A "Nova Shop" storefront API (Python standard library + SQLite, no external dependencies) fronted by a dedicated APIG gateway:

- 5 REST APIs: status (mock), catalog, inventory, create order, get order
- App authentication with AppCodes and per-API credential authorization (buyer vs viewer)
- Two published environments (RELEASE / DEV) routed by environment variables
- Request throttling and IP access-control policies
- LTS access logs, Cloud Eye metrics, and backend fault injection/recovery

## Repository structure

```
├── Huawei_Cloud_APIG_Ecommerce_Workshop_Runbook.md   # Full step-by-step lab guide
├── workshop_results.md                              # Reference output of a verified run
└── src/
    ├── backend.py         # Shop API server (stdlib only: http.server + sqlite3)
    ├── check.py           # Acceptance test — runs against backend directly or via APIG
    ├── storefront.py      # Optional loopback web UI proxy (keeps AppCode server-side)
    ├── nova-shop.service  # systemd unit for the backend on ECS
    └── setup-ecs.sh       # ECS install: packages, service user, systemd enablement
```

## Quick start

1. Provision an ECS (Ubuntu) and a security group per the runbook (Lab 0).
2. Copy `src/` to the ECS and run the setup:

   ```bash
   cd src && sudo bash setup-ecs.sh
   ```

3. Verify the backend directly (isolated instance, does not consume seed data):

   ```bash
   BASE_URL=http://127.0.0.1:18080 python3 check.py --direct
   ```

4. Follow the runbook from Lab 2: create the APIG gateway, publish the APIs, then run the same acceptance script through the gateway:

   ```bash
   export BASE_URL='https://REPLACE_WITH_APIG_DEBUG_HOSTNAME'
   export BUYER_CODE='...'
   python3 check.py
   ```

Expected result: 10–11 `PASS` lines ending in `ALL CHECKS PASSED` — see [`workshop_results.md`](workshop_results.md).

## Labs

| Lab | Topic |
|---|---|
| 0 | Prerequisites, cloud resources, security configuration |
| 1 | Deploy the backend on ECS as a systemd service |
| 2 | Create the APIG gateway, mock + HTTP APIs, publish |
| 3 | App authentication and credential authorization |
| 4 | End-to-end transaction and data reconciliation |
| 5 | Publish to DEV and RELEASE with environment variables |
| 6 | API policies: throttling and IP access control |
| 7 | Monitoring (LTS, Cloud Eye), failure injection and recovery |

## Notes

- The backend uses only the Python standard library; no pip packages are required.
- The catalog and orders use synthetic MXN data; no real payments or personal data are involved.
- Do not commit credentials. Keep AK/SK, AppCodes and ECS passwords out of this repository (`.gitignore` already excludes `*.env` and credential files).
- Appendix C of the runbook documents how the lab was reproduced end-to-end through the APIG OpenAPI (agent/CI mode).
