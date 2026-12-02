// Reassemble independent pacing shards for the unchanged exact-head merger.
import { mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs"
import { join } from "node:path"
import { comparisonKey, comparisonPacing, comparisonSeeds, expectedComparisonKeys, matchesComparisonFixture } from "./comparison-matrix.mjs"

const [raw, output] = process.argv.slice(2)
const sha = process.env.VOICE_DUPLEX_SOURCE_SHA
const candidate = "guarded-timeout-380-300"
if (!/^[a-f0-9]{40}$/.test(sha ?? "") || !raw || !output) throw Error("Missing exact SHA or paths")
const files = comparisonSeeds.flatMap(seed => comparisonPacing.map(pacing => `buffer-${seed}-${pacing}.json`))
if (JSON.stringify(readdirSync(raw).sort()) !== JSON.stringify(files.sort())) throw Error("Missing or unexpected pacing shards")
const complete = []
for (const seed of comparisonSeeds) {
  const expected = expectedComparisonKeys([seed])
  const results = [], violations = []
  for (const pacing of comparisonPacing) {
    const x = JSON.parse(readFileSync(join(raw, `buffer-${seed}-${pacing}.json`), "utf8"))
    if (x.sourceSha !== sha || x.candidate !== candidate || x.shardSeed !== seed || x.shardPacing !== pacing ||
        x.synthetic !== true || !Array.isArray(x.violations) || !Array.isArray(x.results)) throw Error("Invalid pacing shard identity")
    for (const row of x.results) {
      const s = row.scenario
      if (s.seed !== seed || s.pacing !== pacing || !matchesComparisonFixture(s) ||
          s.startupCandidate !== (s.policy === "adaptive" ? candidate : undefined) ||
          !expected.delete(comparisonKey(s))) throw Error("Invalid, competing, or duplicate paired scenario")
      results.push(row)
    }
    violations.push(...x.violations)
  }
  if (expected.size) throw Error("Incomplete pacing shards for seed " + seed)
  complete.push({ sourceSha: sha, candidate, shardSeed: seed, synthetic: true, violations, results })
}
mkdirSync(output, { recursive: true })
for (const x of complete) writeFileSync(join(output, `buffer-shard-${x.shardSeed}.json`), JSON.stringify(x) + "\n")
