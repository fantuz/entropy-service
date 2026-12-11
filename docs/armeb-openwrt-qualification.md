# ARMEB/OpenWrt low-memory qualification

This procedure records evidence for a **big-endian ARM** service candidate on
an OpenWrt/Linux device with at most 32 MiB reported RAM. It does not add an
ARMEB release target. The standard Go toolchain does not provide
`GOOS=linux GOARCH=armeb`; a normal `linux/armv7` archive is little-endian and
is not a substitute. Record the non-standard toolchain, target triplet, loader
and libraries that produced and ran the candidate.

[Issue #165](https://github.com/fantuz/entropy-service/issues/165) remains the
physical qualification tracker. Compilation and QEMU results are useful but do
not satisfy its memory or endurance gates.

## Evidence levels

| Level | What it establishes | What it does not establish |
| --- | --- | --- |
| `compilation` | The recorded toolchain produced an ARMEB binary. | That the target loader can start it, or that it fits the device. |
| `emulation` | The binary starts with the recorded emulator/root filesystem and reaches readiness. | Physical RSS, available RAM, timing, kernel or device behaviour. |
| `physical` | The named device completed the recorded USB-root or RAM-image run. | Other hardware, firmware, workloads or entropy quality. |

The validator accepts complete records at each level but
`--require-physical-pass` accepts only physical evidence. A blank template,
partial run, `not_tested` gate, little-endian target or declared hash that does
not match its evidence file is rejected. Every completed record includes a
hashed `build_report`; emulation and physical records also include a hashed
`runtime_report`. Physical records add the resource, query and kernel evidence.
Compilation and emulation records cannot carry a physical stage, device-memory
measurements, RAM-image metadata or physical acceptance results. Those result
fields remain `not_tested` or `blocked` until a physical record is created.

## Prepare a record

Copy the [schema-v1 template](hardware-validation/armeb-openwrt-record.template.json)
and its evidence into a new dated directory. Do not edit the template in place.

```sh
mkdir -p docs/hardware-validation/armeb/2026-12-11-board-alias/evidence
cp docs/hardware-validation/armeb-openwrt-record.template.json \
  docs/hardware-validation/armeb/2026-12-11-board-alias/record.json
```

Change `record_status` to `complete` only when every field required by the
chosen evidence level has an observation. Select `compilation`, `emulation` or
`physical`; do not label an emulator physical. Use a full source commit or
release tag and hash the exact binary. Record build and service flags without
credentials. Keep certificate private keys outside the repository.

On the target, capture identity before load:

```sh
uname -a
cat /etc/openwrt_release
grep -E '^(MemTotal|MemAvailable):' /proc/meminfo
readelf -h ./entropy-server
readelf -l ./entropy-server
sha256sum ./entropy-server
```

`readelf` must report big-endian ARM. Capture the actual interpreter and needed
libraries, not merely the toolchain's intended values. Start the candidate from
USB-root with the exact recorded flags and wait for readiness. Keep the load
generator on another host so its memory is not charged to the target.

## Sample resources and queries

Let `PID` identify only the tested server. The following target-side loop saves
UTC time, process RSS/high-water RSS and whole-system available memory once per
second. Preserve its output even when a gate fails.

```sh
printf 'utc,rss_kib,hwm_kib,mem_available_kib\n' > evidence/resources.csv
while kill -0 "$PID" 2>/dev/null; do
  rss=$(awk '/^VmRSS:/ {print $2}' "/proc/$PID/status")
  hwm=$(awk '/^VmHWM:/ {print $2}' "/proc/$PID/status")
  available=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
  printf '%s,%s,%s,%s\n' "$(date -u +%FT%TZ)" "$rss" "$hwm" "$available" \
    >> evidence/resources.csv
  sleep 1
done
```

From the separate load host, use a CA file and hostname that verify the tested
certificate. `-k`/`--insecure`, an IP absent from the certificate SANs, HTTP,
or a locally generated response does not pass the TLS gate.

```sh
curl --fail --show-error --cacert qualification-ca.pem \
  'https://armeb-host.example:8443/v1/data/random?bytes=4096' \
  --output received.bin
test "$(wc -c < received.bin)" -eq 4096
```

For the concurrency gate, arrange eight sufficiently long requests to overlap,
record start/end monotonic times and response status/size for each, and confirm
the overlap from those intervals. Merely starting eight shell jobs is not proof
of overlap. Rejections and server-side serialization do not pass. Continue a
fixed successful workload for at least one hour and retain query results.

Before and after the run, save kernel messages available to the operator. The
record must report zero OOM events and service restarts; an empty or access-
restricted log should be explained rather than invented.

```sh
dmesg > evidence/kernel.log
sha256sum evidence/resources.csv evidence/queries.jsonl evidence/kernel.log
```

The physical thresholds enforced by the validator are:

- idle RSS at most 6 MiB;
- RSS after the verified TLS query at most 9 MiB, with its peak recorded;
- peak RSS at most 12 MiB while eight requests demonstrably overlap and finish;
- `MemAvailable` never below 2 MiB (4 MiB is the operating aim);
- at least 3,600 seconds with fixed load, successful queries, no OOM, restart,
  query error or sustained post-warm-up RSS growth.

Record the actual sampling interval. It must be no more than one second, and
`(sample_count - 1) * sample_interval_seconds` must cover the full declared
endurance duration. The minimum observed `MemAvailable` cannot exceed the
pre-test value, and neither can exceed `MemTotal`.

Run the record validator from the repository root:

```sh
python3 scripts/validate_armeb_qualification.py \
  --require-physical-pass \
  docs/hardware-validation/armeb/2026-12-11-board-alias/record.json
```

The tool reads every referenced evidence file relative to the record, rejects
path escapes and recomputes SHA-256. Validation checks internal consistency; it
does not authenticate the operator, prove that summaries were derived from the
raw files or make an entropy-quality claim. Hashes establish file identity, not
the truth of an observation. Review the raw observations, summary calculations
and commands before accepting a record.

## RAM-image gate

Only after USB-root passes, build a separate `stage: "ram-image"` service-only
image from the exact binary, loader and libraries. Link its record to the
USB-root record in the same record directory, record that JSON file's relative
path and SHA-256, hash the image and manifest, and state that the rescue image
was left unchanged. The validator reads and hashes the parent, revalidates its
physical USB-root pass and requires the same binary, loader and libraries; an ID
alone is not proof. Boot the RAM image and repeat every resource, TLS,
concurrency and one-hour gate: a RAM-backed filesystem changes the
available-memory boundary. Keep both records. Never replace a failed
observation with the USB-root result.
