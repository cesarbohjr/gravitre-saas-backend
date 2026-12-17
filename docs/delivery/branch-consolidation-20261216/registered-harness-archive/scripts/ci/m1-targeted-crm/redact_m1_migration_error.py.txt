"""Only export bounded migration failure identifiers; never SQL or log text."""
import re
from pathlib import Path
import json
import sys

def classify(log):
    # Supabase CLI prints the migration filename and SQLSTATE; neither includes data.
    names = re.findall(r"Applying migration ([0-9]{14})_[a-z0-9_]+\.sql",log)
    states = re.findall(r"\bSQLSTATE\s+([0-9A-Z]{5})\b",log)
    number = re.findall(r"\bAt statement:\s+(\d{1,4})\b",log)
    return {"migration_version":names[-1] if names else None,
            "sqlstate":states[-1] if states else None,
            "statement_index":int(number[-1]) if number else None}

if __name__=="__main__":
    path, checkout, tree = sys.argv[1:]
    if any(re.fullmatch(r"[a-f0-9]{40}",x) is None for x in (checkout,tree)):
        raise ValueError("missing immutable identity")
    data=classify(Path(path).read_text(errors="replace")[-200000:])
    print(json.dumps({"checkout":checkout,"tree":tree,"phase":"extend_disposable_schema",
                      "migration_diagnostic":data,"m1_certified":False}))
