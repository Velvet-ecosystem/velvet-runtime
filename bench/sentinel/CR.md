# Sentinel cryptography bench

Keep live promotion on hold. This checkout changes offline fixtures only.
Review [NIST transition guidance](https://csrc.nist.gov/News/2026/accelerating-cryptographic-algorithm-transition) separately from local deployment policy.

## Inventory

The [baseline inventory](inventory-cr1.json) records 14 tracked Git snapshots before migration. Only Runtime returned candidates. S2 and S7 are historical. The shared verifier covered device proofs, review, containment, module approvals and recovery. The SSH example was a provisioning recommendation. Actual SSH host keys, operator keys and negotiated algorithms remain unknown.

Run python3 crypto_inventory.py /path/to/checkout with one or more trusted repository roots. It scans committed HEAD text using Git. Inspect paths privately before sharing. Matches require review. An empty list cannot rule out aliases, indirect dependencies, defaults, other branches, firmware, binaries or installed credentials. Fifteen additional repositories still need local scans. Include mobile signing and transport settings in that review.

## Trust boundary

signature_provider.py pins ML-DSA-65 at build time. The provider owns parsing, fingerprint namespace and verification. Keep the same contract for a reviewed replacement. A peer cannot choose a provider. Missing backend support must stop this bench. No Ed25519 fallback. The public key is 1952 bytes and each signature is 3309 bytes. Preserve existing domain-specific message formats. The ML-KEM-768 test exercises library interoperability within one process only. It provides no peer authentication or channel security.

Use fresh isolated test directories and independent test keys for each role. Never overwrite old registries or automatically import old approvals. Keep historical evidence offline. Confirm new owner pins independently and re-enroll only approved peers. Preserve revocations and rollback floors before any future migration. No production rotation or recovery tooling ships here.

## Before promotion

Run the README checks on each target. Record memory, latency, persistent storage, transport limits and recovery after restart. Confirm stale keys, revoked devices and downgraded requests stay rejected across restart. Validate authenticated transport separately. Require a reviewed rotation and rollback rehearsal before touching deployed trust. Leave existing SSH access and deployed signing identities intact.
