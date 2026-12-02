import { readFileSync, writeFileSync, readdirSync } from "node:fs"
import { join } from "node:path"
import { comparisonKey, comparisonSeeds, expectedComparisonKeys, matchesComparisonFixture } from "./comparison-matrix.mjs"
const [dir, output] = process.argv.slice(2)
const sha = process.env.VOICE_DUPLEX_SOURCE_SHA
if (!/^[a-f0-9]{40}$/.test(sha ?? "")) throw Error("Missing exact source SHA")
const files = readdirSync(dir).sort()
if (JSON.stringify(files) !== JSON.stringify(comparisonSeeds.map(s=>`buffer-shard-${s}.json`))) throw Error("Missing or unexpected shard files")
const results = [], violations = [], seen = new Set()
for (const seed of comparisonSeeds) {
  const expected = expectedComparisonKeys([seed])
  const x=JSON.parse(readFileSync(join(dir,`buffer-shard-${seed}.json`),"utf8"))
  if (x.sourceSha!==sha || x.synthetic!==true || x.shardSeed!==seed || x.results.length!==expected.size || !Array.isArray(x.violations)) throw Error("Invalid shard "+seed)
  for(const row of x.results) {
    const s=row.scenario,k=comparisonKey(s)
    if(!expected.delete(k)||seen.has(k)||!matchesComparisonFixture(s)) throw Error("Invalid paired scenario "+k)
    seen.add(k);results.push(row)
  }
  if(expected.size) throw Error("Incomplete shard "+seed)
  violations.push(...x.violations)
}
writeFileSync(output,JSON.stringify({synthetic:true,sourceSha:sha,results,violations,shards:files},null,2)+"\n")
console.log("Validated "+results.length+" distinct paired scenarios")
