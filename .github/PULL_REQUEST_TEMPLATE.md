## Summary

<!-- What changes and why. Link the issue and the ADR (or its amendment). -->

## Guarantees and tests

<!-- Each guarantee this adds or changes, with the test that shows it in positive and in negative. -->

## Checklist

- [ ] `python3 -m unittest discover -s plugin/hooks/tests` and `-s scripts/tests` pass
- [ ] `claude plugin validate ./plugin --strict` passes
- [ ] A change under `plugin/` raises `version` and adds a `CHANGELOG.md` entry
