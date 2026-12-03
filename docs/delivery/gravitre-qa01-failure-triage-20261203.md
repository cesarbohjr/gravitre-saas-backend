# QA01 exact-source failure triage

The comprehensive backend run tested `bd4d216ce0a63a7d498cd212b505f607573e5bad`
in GitHub Actions 46997523576. Its checksum-verified artifact contains
18,185 JUnit cases, 97 skips, six failures and no errors. Targeted prior gates
were green. This revision is not eligible for promotion.

* Native reference SDK imports now run in QA01's mandatory isolated SDK
  environment, alongside the two existing SDK modules. The broad runner
  excludes that file only because all its cases are run by the required
  isolated step. The compiler verifies exact one-to-one suite ownership.
* The live Voice trace fixture uses an actual downstream frame direction;
  the gate-order assertion checks current optional prefetch wiring.
* The cancellation case applies the real Voice readback version binding;
  pre-readback confirmation and later replay both remain blocked.
* The shared connector revocation case patches the current executor boundary
  and independently checks that no durable claim is reserved.
* Voice durable seed records its refresh clock at seed start. The original
  one-read regression is unchanged, and the new test permits later text
  refresh once the bounded interval elapses.

All fixes are isolated on the QA budget development branch. A new full
exact-source run is necessary. These changes do not certify physical Voice,
provider operation, the combined recovery branch, or release readiness.
