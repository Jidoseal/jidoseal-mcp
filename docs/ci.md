# Gate a build on JidoSeal tier

`jidoseal --root <dir>` exits 0 whatever tier it finds: it reports, it does not judge. To fail a
build when the folder is below a tier, read the manifest it writes. This workflow fails when the
folder is below Bronze and names the files that hold it back; change `WANT` to `okf-certified`,
`silver` or `gold` as needed. Engine 0.3.0 grades against OKF Folder Criteria v1.1.0 by default
and writes tiers under the key `grade`, for the folder and for each file. (Under
`--criteria 0.9.2` the output is the old one: the key is `tier`, with the old names.)

```yaml
# .github/workflows/jidoseal.yml
name: knowledge-base tier
on: [pull_request]
jobs:
  jidoseal:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12" }
      - run: pip install "jidoseal>=0.3.0"
      - run: jidoseal --root docs/          # the folder of markdown to check
      - name: fail below the wanted tier
        env: { WANT: bronze }
        run: |
          python - <<'PY'
          import json, os, sys
          order = {"none": 0, "okf-certified": 1, "bronze": 2, "silver": 3, "gold": 4}
          want = os.environ["WANT"]
          m = json.load(open("docs/.jidoseal/manifest.json"))
          corpus = m["corpus"]
          report = corpus["okf_versions"]
          print(f"folder grade: {corpus['grade']}; passes the rules of OKF: {report['rules_pass'] or 'no version'}")
          for f in report["broken_frontmatter"]:
              print(f"frontmatter does not parse: {f}")
          for f, e in sorted(m["files"].items()):
              if e["grade"] != "none" and order[e["grade"]] < order[want]:
                  print(f"below {want}: {f}")
          failed = order[corpus["grade"]] < order[want]
          sys.exit(1 if failed else 0)
          PY
```

The folder's grade is that of its lowest graded file: one with frontmatter that parses and a
`type`. A plain note with no frontmatter is not graded and does not fail this gate, because OKF
v0.3 allows it. To fail on such notes too, also require OKF v0.2: add
`or "0.2" not in report["rules_pass"]` to the `failed` line. A folder of any size can
pass this gate; a certificate also needs 25 graded files.

The scan runs entirely on the CI runner and, by JidoSeal's own account, sends nothing anywhere (see the README's "What leaves your machine" for how to check). It writes `docs/.jidoseal/manifest.json` and `progress.ndjson`.
From engine 0.1.4 on, the `jidoseal` CLI refuses a folder whose symlinks lead outside it, and exits with status 2, so such a folder fails the job instead of being scanned.
Add `.jidoseal/` to `.gitignore` so scan records are not committed.
