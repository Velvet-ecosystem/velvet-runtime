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

## CR5 device rotation and lost-key recovery

Use a new offline ML-DSA-65 S6 fixture. Before initialization, enroll test devices.
Provision a separate recovery key under independent custody. Review the site and
both fingerprints locally. Sign rotation.recovery_pin(site, owner_public, recovery_public)
with the owner key. Pass recovery_key and recovery_consent to ProtectedRegistry.initialize
once. Historical fixtures without this step cannot rotate. Never silently reset them.

1. For routine rotation use mode rotate. For a lost key, first isolate the peer
   through S6, then use mode recover. A revoked or disabled peer cannot use either flow.
2. Call rotation.prepare(registry, peer, replacement_public, mode). Independently
   confirm the site, peer, fingerprints, mode, scope and generation. The owner signs
   both returned byte strings in order, yielding owner_signature and enrollment_signature.
3. The current device signs the first message prefixed with the ASCII bytes witness/.
   In recovery the pinned recovery authority provides this witness instead. The new
   device signs the same first message prefixed with replacement/. Use distinct keys
   across device, owner, review, recovery and software signing roles.
4. Pass the same four inputs to rotation.commit with owner_signature,
   enrollment_signature, witness_signature and replacement_signature as keywords.
   If state changed, review again. Never automatically retry a stale authorization.
5. Reopen the registry and verify the new binding. Recovery retains isolation.
   Only a separately reviewed S6 recover command on the new generation releases it.
   Reopen local lanes and issue fresh challenges. Retire old device private material
   according to the operator's key custody procedure.

The trusted dispatcher and SQLite store are local. Retired public keys stay reserved
inside this registry. The transaction preserves existing revocations. Restoring an
older database can still undo these protections. The crash test exits before commit
on Linux. Physical power loss, external rollback protection, secure key storage,
owner or recovery authority replacement, legacy database import and synchronization
across hosts remain outside this bench. Losing the owner key requires a separate
recovery design. No remote caller may control the trusted dispatcher.
