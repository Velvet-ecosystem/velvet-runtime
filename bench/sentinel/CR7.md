# CR7 resource measurements

Live deployment stays on hold. These measurements cover one Linux process acting
as Founder and eight simulated Hive clients. No physical board or radio was attached.
Use the same bench on another compatible Linux host to collect comparable local data.

## Repeat locally

From this directory use the isolated environment described in README.md.

    python3 -B cr7_bench.py --payload 244 --rounds 256
    python3 -B check_cr7.py

The second command is optional and needs a desktop C99 compiler. The first prints
JSON to stdout. Keep local reports private. Run in a fresh process for each trial.
Payload means usable record bytes after link overhead. Range is 1 through 3378.
Rounds range from 1 through 2048. For comparisons use the same round count.
For the reference measurements each command was prefixed with taskset -c 0
on a host where CPU 0 was available. CPU affinity does not emulate an embedded CPU.

The bench provisions a disposable CR5 SQLite registry and eight independent client
keys. It runs eight warmups, then round-robin signed CR6 exchanges. Simulated idle
time between batches of 32 lets the normal dispatcher windows expire. The clock
still advances during each exchange. No rate limits change in Runtime. These
figures measure local processing only. Do not infer sustained throughput or radio
latency. Timing includes opening and checking the database, copying records in
memory, validating context, signing and checking the observation. Key generation
and enrollment are outside the timed exchanges. Stage and process CPU times are
in microseconds. Percentiles use nearest rank.

## Reference run

Linux x86-64, CPython 3.12.16, cryptography 50.0.0, one permitted logical CPU.
Three processes per payload, 256 measured exchanges each. The request was 314
bytes with these labels and the signed reply was 3378 bytes. Ranges below span
the three per-run percentiles. They are not pooled or device performance limits.

| Payload bytes | Request chunks | Reply chunks | Median ms | P95 ms | Worst ms |
|---:|---:|---:|---:|---:|---:|
| 20 | 16 | 169 | 3.10–3.51 | 7.30–13.19 | 45.31 |
| 244 | 2 | 14 | 2.82–3.06 | 6.05–6.79 | 16.21 |
| 1024 | 1 | 4 | 3.07–3.41 | 7.01–7.46 | 27.11 |

All nine processes reported 20992 KiB peak RSS including Python, libraries,
both roles and setup. Each test registry occupied 122880 bytes on disk.
Neither value is the RAM requirement of a device signer. Link events, retries,
flash writes over time, energy use and contention on actual targets remain unknown.
Do not infer an optimal payload from these host timing differences.

## Bounded records and smaller clients

cr7_frames.receive validates the declared length before allocating one record,
consumes nonempty bounded chunks and returns an immutable copy. This temporarily
holds two copies. Pass complete records to the CR6 context and signature checks
before using them. The trusted adapter must delimit records, enforce deadlines,
bound concurrent streams and preserve order. This helper provides no transport.

cr7_sender.h emits a reply from an existing nonce and signature using caller-owned
scratch equal to one usable payload. It allocates no heap and does not sign,
store keys or provide authentication. The sink must consume bytes synchronously.
Discard the whole record on error. check_cr7.c is a desktop fixture harness,
not board firmware. It compares the complete output to the public CR6 vector for
every payload size and checks early abort and invalid inputs.

On Founder or Hive measure cold startup, peak RSS, free memory and tail latency
under normal workloads. For a native wearable or microcontroller, separately
measure signer workspace, stack high-water mark, transport buffers, power and
reassembly latency. Verify with a real peer before enabling a link. Leave an
unsupported peer disconnected. Keep signature verification and authority checks
intact even when resources are limited.
