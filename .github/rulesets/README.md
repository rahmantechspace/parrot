# Branch rules

`protect-main.json` is the rule for the `main` branch. It has been in force since 6 Dec 2026, the day the
repository became public (GitHub offers branch rules on a free account only for public repositories). On
GitHub it is ruleset 24843624.

What it does:

- `main` cannot be deleted and its history cannot be overwritten (no force-push).
- A change reaches `main` only through a pull request. No approval is required: this is a one-maintainer
  project, and a required approval would lock the maintainer out.
- The pull request can be merged only when both test jobs of `ci.yml` have passed: "Tests (Windows)" and
  "Tests (macOS)". A test keeps these names the same as in the workflow.
- Nobody bypasses it, the owner included.

How it was applied, should it ever have to be done again, in this order:

1. Make the repository public.
2. In `.github/workflows/ci.yml`, add `push` and `pull_request` to `on:` so the tests run by themselves. Until
   they do, no pull request can pass the rule.
3. Create the rule:

       gh api repos/rahmantechspace/parrot/rulesets --method POST --input .github/rulesets/protect-main.json

4. Check it: Settings → Rules → Rulesets shows `protect-main` as Active, and a direct `git push origin main`
   is refused.

To change the rule, edit the file and send it:

    gh api repos/rahmantechspace/parrot/rulesets/24843624 --method PUT --input .github/rulesets/protect-main.json

The edit itself reaches `main` through a pull request, like any other change.
