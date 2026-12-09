# Nexus historical registry crosswalk

**NEXUS-LEARN-001 remains open.** [Machine-readable crosswalk](nexus-phase-a-registry-crosswalk-20261203.json)
covers all **126 literal declarations** from the five previously sampled
registries on exact canonical source `5fb76af23e17aacc0c977765798195e9a0f9bc0e`;
it is not a count of distinct, running or trained capabilities. Reproduce with
`python scripts/audit-nexus-registry-crosswalk.py 5fb76af23e17aacc0c977765798195e9a0f9bc0e`
in a clone containing that commit and prior audit seed `80b660f`. The retained
JSON was reproduced byte-for-byte; SHA-256
`8506be799e5db3ea4371402137eb2eb1e1e8ecc0c7adb271997962efb82bc088`.
Seven focused scanner tests cover literals, relative imports, aliases, missing
targets and false certainty about unreachable code.

| Static disposition | Entries |
|---|---:|
| At least one imported-symbol call hint | 113 |
| Import found without a direct call hint | 7 |
| Bound module exists but no static import found | 5 |
| No literal module binding | 1 |
| Historical declaration absent on canonical source | 0 |

The scanner parsed 1,487 application Python files without syntax errors.
It records 39 shared implementation-module groups. These are review leads,
not proof of duplicated authority or grounds for removal. An imported symbol
can be shadowed or appear in a disabled branch. The scanner neither resolves
dynamic loading/dispatch nor observes live invocation. All runtime-influence
and deployment fields remain UNVERIFIED.

## Concrete reconciliation queue

- Five architecture entries have existing implementations without static
  application imports: agent handoff protocols, business digital twin, digital
  twin service, multi-agent swarm orchestration, and RADS. Their declarations
  say live or partial, but that alone proves nothing about current use.
  Start by confirming whether the current router, agent council, simulation or
  context paths supersede them or dynamically load them; then document an
  owner-approved disposition. Do not activate them or create duplicate routes.
- Cognitive architecture is a registry umbrella without a literal module
  binding. Connect it to the audited CognitiveTurnKernel, context and runtime
  contracts before counting it as a separate capability.
- Seven ML entries have factory bindings but no direct imported-symbol call
  hint outside static paths: active learning, agent planning, graph neural
  networks, meta learning, neuro-symbolic reasoning, retrieval memory learning,
  and self-supervised embeddings. Check actual factory call paths, loaded
  artifact, eligibility/consent, deployment and decision influence separately.
- Finish named capability ablations against the common typed/spoken path and
  reconcile the September experience map. The companion sales score uses
  synthetic routing outcomes. No specific consent-cleared historical cohort
  has been established, so do not import raw customer CRM data as a substitute.

No runtime, production state, consent policy or learning setting was changed.
