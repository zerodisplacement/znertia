## Summary

Describe what this PR changes and why.

## Scope

- [ ] README / docs
- [ ] Installer
- [ ] Deployment
- [ ] Desktop source (`src/`)
- [ ] Tests
- [ ] CI / repo metadata

## Risk / impact

- What could break?
- Does this affect install, deploy, privilege boundaries, or security?

## Validation

List commands run and results:

```sh
# example
sh -n install.sh
python3 -m compileall -q installer deploy tests
python3 -m unittest discover -s tests -t . -v
git diff --check
```

## Documentation

- [ ] Docs updated (if needed)
- [ ] N/A

## Notes for reviewers

Anything reviewers should pay special attention to.
