# Changelog fragments

Every pull request with a user-visible change adds one file here. At release
time [towncrier](https://towncrier.readthedocs.io/) collates the files into
`CHANGELOG.md` under the version's heading. towncrier orders and places the
text; it writes none of it. The decision and the release flow are in
[ADR-051](../contributor/adr/051-the-changelog-is-collated-from-fragments.md).

## Name

```text
changelog.d/<PR number>.<type>.md
changelog.d/+<slug>.<type>.md      # before the pull request has a number
```

The number becomes the link to the pull request. Rename a `+` fragment to its
number once the pull request is open, or leave it: it is collated without a
link. Never put a tracker key in the name. Like a commit message, a file name
here is public and permanent.

Two changes of one pull request in two types are two files
(`212.breaking.md`, `212.added.md`). Two entries of one type in one pull
request are `212.fixed.md` and `212.fixed.1.md`.

## Type

| `<type>`     | Section          | For                                               |
|--------------|------------------|---------------------------------------------------|
| `breaking`   | Breaking changes | Anything that makes working code or config fail   |
| `added`      | Added            | A new command, flag, API, plugin or setting       |
| `changed`    | Changed          | Existing behaviour that works differently         |
| `deprecated` | Deprecated       | Still works, will be removed                      |
| `removed`    | Removed          | Gone, after a deprecation or as a breaking change |
| `fixed`      | Fixed            | A bug that no longer happens                      |
| `security`   | Security         | A vulnerability fixed or an exposure closed       |
| `known`      | Known issues     | A problem the release ships with, and its workaround |

The sections render in that order, so an upgrader reads breaking changes
first. A breaking change goes under `breaking`, not under `changed` with
"(breaking)" written into it.

## Content

One entry, written as entries in `CHANGELOG.md` have always been written: what
the change does to the reader, before and after, and the code to change. Start
with a bold sentence that states the consequence. A change to one plugin names
the package in its first words. Do not start with `- `: towncrier adds the
bullet.

````markdown
**`rc.config.get()` no longer returns vault values.** It returned the bare
string even when the job declared the field `Secret[str]`. Do this instead:

```python
token = config.token.get_secret_value()   # was: rc.config.get("token")
```
````

Preview what the next release will say:

```bash
uv run towncrier build --draft --version next
```

## No fragment

CI's `changelog-fragment` check asks every pull request for one. It does not
ask when the change touches no code (workflow YAML, root Markdown, the
committed graph, documentation pages), when the pull request only deletes
fragments after a release, or when the pull request is labelled
`no-changelog`. Use the label for internal tooling, tests and CI. If a reader of
the release notes would notice the change, it needs a fragment.
