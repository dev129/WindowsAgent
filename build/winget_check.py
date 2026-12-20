"""CI only: checks the manifests against winget's official JSON schemas (used when the winget CLI
itself isn't available on the runner)."""
import json
import sys
import urllib.request
from pathlib import Path

import jsonschema
import yaml

class Loader(yaml.SafeLoader):
    """winget reads dates as text, like YAML's core schema; drop PyYAML's timestamp guess."""


Loader.yaml_implicit_resolvers = {k: [r for r in v if r[0] != "tag:yaml.org,2002:timestamp"]
                                  for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()}

d = Path(sys.argv[1])
ok = True
for f in sorted(d.glob("*.yaml")):
    data = yaml.load(f.read_text("utf-8"), Loader=Loader)
    kind = {"version": "version", "installer": "installer", "defaultLocale": "defaultLocale"}[data["ManifestType"]]
    mv = data["ManifestVersion"]
    url = f"https://raw.githubusercontent.com/microsoft/winget-cli/master/schemas/JSON/manifests/v{mv}/manifest.{kind}.{mv}.json"
    schema = json.loads(urllib.request.urlopen(url, timeout=60).read())
    errs = list(jsonschema.Draft7Validator(schema).iter_errors(data))
    print(f.name, "schema OK" if not errs else "ERRORS")
    for e in errs:
        ok = False
        print("  ", list(e.path), e.message)
print("WINGET SCHEMA OK" if ok else "WINGET SCHEMA FAILED")
sys.exit(0 if ok else 1)
