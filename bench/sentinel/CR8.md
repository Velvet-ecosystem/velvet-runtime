# CR8 downgrade checks

**Offline fixtures only. Keep live promotion on hold.** The CR6 wire format
is unchanged. Recreate disposable CR6 registries and S7/S8 release fixtures in
new directories. Old status databases, release stores, signatures and sealed
images are incompatible. Preserve old data for review. Never reset a deployed
store, silently import a previous approval or erase a revocation to get past
a mismatch.

## Device and software boundaries

- StatusRegistry binds the local root to the CR6 ML-DSA-65 profile. A generic
  S2 or S6 registry cannot open it, and a status dispatcher cannot open an
  earlier generic registry. Each peer still needs the exact signed CR6 challenge.
  This verifies protocol behavior only. It cannot attest the remote OS version.
- The signed manifest includes the CR8 profile and signature suite. Both update
  and repair approvals cover it. A provisioned module pins its developer,
  dependency inventory and minimum release. Reopening with changed pins or
  a different minimum fails on use. Treat any policy change as a separate,
  reviewed migration. The sequence is a trusted publisher release number.
- Supply Verifier.provision with minimums={"audio": 7} for a single audio
  fixture, or provide one positive integer per approved module. Recovery.create
  takes minimum=7 for the same example. Pass matching minimums to Verifier
  on reopen. The compatibility default of 1 is for fresh synthetic tests.
- A lower staged release cannot displace a newer staged candidate. Activation
  still checks the expected manifest, settings and health. A repair must match
  the committed release and settings. Use Recovery for slot history, since
  Verifier.check would otherwise advance history without activating a slot.

## Independent recovery checkpoint rehearsal

The optional checkpoint_reader is trusted local code. Guarded stores require it
on every reopen. The fixture in test_cr8.ExternalHistory keeps a separate record
in memory and restores an old copy of the SQLite database to test rejection.
Run python3 -B -m unittest test_cr8 from this directory before full acceptance.

1. Use a separate trusted record for each installation. The installation digest
   binds the site, target, keys, module, inventory and floor. Identical policy
   copies share this digest, so give each independent unit a distinct site.
2. Only at first provisioning initialize Checkpoint(installation, 0, "", "").
   Never synthesize a zero checkpoint when a record is lost. The reader receives
   the installation digest and returns a Checkpoint or fails closed.
3. After a successful activation, call checkpoint() to revalidate the active
   image. Independently persist the returned record under monotonic control
   and confirm readback before treating the release as protected. Never accept
   a lower sequence or conflicting hashes at the same sequence.
4. On restart or repair, a database below that record or with different hashes
   at the recorded sequence is refused. Keep manual assistance available.
   Recover the matching trusted state offline without lowering the record.

The test does not implement durable checkpoint storage or atomic coordination
between separate stores. The interval before a new record is saved remains
unprotected. Unguarded stores have local history only. This check covers module
recovery, not rollback of a device registry, the bootloader or the verifier
itself. Physical power loss and independent storage still need board tests.
