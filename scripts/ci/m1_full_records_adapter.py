"""Add one read-only export step to a registered journey script, changing nothing else."""
import sys
from pathlib import Path

ANCHOR = 'install -m 644 "$scratch/stack-identity-end.json" "$out/stack-proof.json"\n'
JOURNEY = {"s1": '"$scenario"', "s2": '"$arm"'}
FILES = {"s1": "'(' -name journey.json -o -name readback.json ')'", "s2": "-name 'case-*.json'"}


def adapt(source, kind):
    if source.count(ANCHOR) != 1:
        raise SystemExit("Registered export point changed")
    # A failed export must not change the journey result. The workflow requires the file afterwards.
    step = (
        "phase=export_full_records\n"
        'if install -d -m 700 "$scratch/records" &&\n'
        '    sudo find "$scratch/home" -maxdepth 1 -type f ' + FILES[kind] +
        ' -exec cp -t "$scratch/records" {} + &&\n'
        '    sudo chown -R "$(id -u)" "$scratch/records" &&\n'
        '    python -I "$work/scripts/ci/m1_full_records.py" --config "$stack/config/local.json" \\\n'
        "        --journey " + JOURNEY[kind] + ' --sha "$M1_CANDIDATE" --tree "$M1_TREE" \\\n'
        '        --out "$out/full-records.json" "$scratch"/records/*.json; then\n'
        '    echo "Full records exported"\n'
        "else\n"
        '    echo "::error::Full record export failed"\n'
        "fi\n")
    adapted = source.replace(ANCHOR, ANCHOR + step)
    if adapted.replace(step, "", 1) != source:
        raise SystemExit("Registered script body changed")
    return adapted


if __name__ == "__main__":
    kind, src, dst = sys.argv[1:]
    text = adapt(Path(src).read_text(), kind)
    Path(dst).write_text(text)
