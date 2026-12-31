# Sentinel S10 • Founder commissioning kit

**CR8 compatibility change.** Read [downgrade checks](CR8.md) before creating new status or release fixtures. Keep old stores isolated.

See [cryptographic migration](CR.md) before provisioning. Existing S10 trust databases are incompatible with this bench revision.
See [CR7 resource measurements](CR7.md) for the offline Linux benchmark and optional C sender check.

**HOLD — physical evidence outstanding.** No deployment authority. The UP² was not connected. S10 supplies an evidence checklist and a read-only local report. It does not provision secrets, modify services, configure a firewall or activate controls. Run only on a parked, isolated bench with test data and simulated outputs.

## Run from a reviewed Runtime checkout

This directory is an optional simulation kit. Runtime startup and its dependencies stay unchanged. Use a dedicated Linux Python 3.12 environment with the pin from this directory's requirements.txt. From the repository root run

    cd bench/sentinel
    python3 -B acceptance.py --runtime ../..
    python3 -B check_runner.py

Keep private records outside Git. The local ignore file covers the default report names and the private/ and reports/ folders. Never commit a filled evidence template. S1 through S9 describe historical iterations. Use the commands and counts on this page for S10.

## First visit to the UP²

From the bench/sentinel directory use the board's existing Python 3.8 or newer.

    python3 -B founder.py

Exit 2 with HOLD is expected initially. This command uses the standard library only. It reports basic platform and memory details, CPU count, three historical interface names and the installed dependency pin if visible. It does not scan the LAN, read keys or print addresses. Missing interface names are observations, not proof of isolation. Reference board is UP² Atom x5-E3940 with 8 GB RAM. No specific manufacturer is required.

## Use two separate Python environments if needed

The Runtime project's frozen [baseline runbook](https://github.com/Velvet-ecosystem/velvet-runtime/blob/d43eb18e76ccb22fa00cf43743206accb241e034/docs/up2_python38_first_wake_runbook.md) covers Python 3.8–3.12. The [earlier first-wake candidate](https://github.com/Velvet-ecosystem/velvet-runtime/blob/d43eb18e76ccb22fa00cf43743206accb241e034/docs/up2_first_wake_runbook.md) requires 3.10–3.12. Record the actual candidate and commits. Do not switch a deployed checkout to match the kit.

Sentinel's cryptography 50.0.0 pin excludes Python 3.8. The checker is separate from that suite. Its Python 3.8 syntax was checked on 3.12, with no physical 3.8 run. Use an isolated, prepared Linux Python 3.12 environment with trusted offline wheels for the full bench. Leave the system Python alone. See S2.md for wheel installation. No interpreter, wheelhouse or Runtime checkout is bundled.

## Board evidence in order

Copy evidence-template.json to evidence.json once. For each completed observation set result to pass or fail and reference to a local evidence label. Leave untested rows pending. Keep raw reports on the board. Do not put names, UUIDs, secrets, phone numbers or medical data in labels. The checker validates declarations, not their truth.

| Gate | Acceptance evidence |
|---|---|
| board_identity | Confirm board, installed build, OS, candidate, interpreter and commit IDs locally. Identify active service and distinguish the older user service from the Runtime service. Avoid starting a second instance. |
| isolated_bench | Confirm Ghost inputs, disconnected outputs and no real phone delivery, emergency dispatch, CAN transmit or actuator path. Stop if the posture is unclear. |
| runtime_posture | Use the matching reviewed Runtime runbook. Record doctor readiness, verified continuity, Court readiness, read-only routes and disabled physical control. Close the Interface and verify Runtime stays up. Reopen to Waiting for Mister. |
| network_boundaries | Record the actual role of enp2s0, enp3s0 and wlp4s0 or replacements. Check local policy and service bindings for disabled Runtime listener and no unapproved forwarding. On an isolated fixture with a harmless test endpoint verify an allowed positive control and denial of unauthorized cross-node access. Confirm isolation at each host or verified switch boundary. A PoE switch label or missing route alone proves nothing. |
| emergency_independence | From each actual room open the emergency overlay, reach manual help and return. Repeat in a test profile with the Sentinel adapter absent and network unavailable. Confirm local navigation works and no call or message is sent. If the adapter is not integrated, leave the gate pending. |
| performance | Record three board runs, peak worker RSS, elapsed time, idle memory, observed temperature and foreground response during a run. Check for stalls, throttling or out-of-memory events. Compare against an operator-defined board budget. No measured board budget exists yet. |
| restart_recovery | On disposable state only, confirm a quarantined peer remains blocked while a second peer stays eligible after restart. Verify the last committed image and configuration match after an interrupted test update. Use the S8 child-exit tests. Never pull power from the live Vault. Repeat final evidence collection after any reboot. |
| vault_identity | Confirm the mounted Vault matches the locally provisioned expected filesystem UUID. With a simulated absent or wrong volume verify protected writes stop and do not spill to eMMC. Do not remove mounted live storage. |

## Final report on the same boot

From this writable extracted directory, with the isolated test interpreter active, run the following using your reviewed Runtime location. The full suite runs trusted Python code, temporary databases and child-process crash tests. It writes acceptance.json here. See S9.md for earlier runner details. The current counts supersede older reports.

    python3 -B acceptance.py --runtime "$HOME/velvet/velvet-runtime"
    python3 -B check_runner.py

Require exit 0 and FULL_BENCH_PASS. A standalone run cannot satisfy the Runtime check. If the selected Runtime checkout lacks the two gateway test modules or the expected APIs, keep HOLD and review the candidate mismatch. Never substitute another machine's passing report. Preserve each performance sample before the next run.

Use a current first-boot snapshot from the matching Runtime runbook. If the reviewed Runtime is already configured in its own environment, its snapshot command from the Runtime root is python3 velvet_cli.py boot-snapshot. Keep it private. Point the checker to the actual file. Run the following from the kit with the board's Runtime interpreter.

    python3 -B founder.py --snapshot "$HOME/velvet/velvet-runtime/.velvet-dev/first-boot-snapshot.json" --bench acceptance.json --evidence evidence.json > founder-report.json

HOLD (exit 2) lists outstanding items. REVIEW_REQUIRED (exit 0) means complete inputs for human review only. Deployment remains false. The snapshot must use the v1 schema, match the local host name, be at most one hour old and show doctor.ready true and actuation_performed false. This last field is a snapshot declaration, not a measurement. The one-hour window is a provisional choice. The benchmark must match the host architecture and a hash of this Linux boot ID. The hash detects accidental mix-ups. It does not authenticate unsigned reports. If boot ID is unavailable the check stays on hold.

## Test record

The updated CR suite expects 260 standalone tests, two mock handoffs and eight Runtime gateway checks. bench-example.json is an older S9 fixture used by test_founder.py. Host reports and historical console logs are excluded. The tests verify simulated controls only. No armed vehicle, emergency response, live network containment, physical power interruption or hardware readiness was demonstrated.
