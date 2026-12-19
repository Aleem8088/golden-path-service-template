# Updating services from the template

Every generated service has a `.copier-answers.yml` that records the template
source (`_src_path`), the template version it was rendered from (`_commit`)
and the answers. That is what makes `copier update` possible: Copier renders
the *old* template version with your answers, diffs it against the *new*
version, and applies that diff to your repo, so your own edits survive.

## For service teams

```sh
git switch -c chore/template-update      # start from a clean working tree
copier update --defaults                 # latest template tag, same answers
git status && git diff                   # review
make check                               # tests, lint, helm lint
```

- `--defaults` reuses the recorded answers. Drop it to be asked again, or
  change one answer: `copier update --defaults --data use_postgres=true`.
- Pin a version: `copier update --defaults --vcs-ref v0.3.0`.
- Conflicts: where the template and your edits touched the same lines, Copier
  leaves inline conflict markers (the default `--conflict inline`) or writes
  `.rej` files with `--conflict rej`. Resolve them like a merge.
- Commit `.copier-answers.yml` with the rest; it now points at the new version.
  Never edit it by hand.

### Keeping updates cheap

- Put business code in new modules and routers rather than rewriting
  `app.py`, `health.py` or `middleware.py`. Template changes to those files
  then apply cleanly.
- Change chart behaviour through values files per environment, not by
  editing `chart/templates/`.
- If you need to diverge from a default for good, keep the diff small and
  write down why in the file; the next update will show it as a conflict and
  the comment explains the decision.

## For template maintainers

- Release by tagging: `git tag v0.4.0 && git push --tags`. `copier update`
  picks the highest PEP 440 tag, so untagged commits on `main` are not shipped
  to services.
- Every change must keep `copier update` working from the previous tag. The
  template tests include an update test (`tests/test_update.py`) that
  renders v0.1.0, edits the service, releases v0.2.0 and updates.
- Renaming or deleting a template question breaks old answer files. Add the
  new question with a default and keep the old one until every service has
  updated past it.
- Removing a file from the template removes it from services on update (the
  diff includes the deletion). Say so in the release notes.

## Why Copier rather than cookiecutter

Cookiecutter generates once. Copier keeps the link between a service and its
template version, so a fix to the Dockerfile, the chart or the CI workflow
reaches every service as a reviewable PR instead of a migration project.
