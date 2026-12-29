**The GitHub Release shows the changelog.** A release's notes on GitHub are
now its section of `CHANGELOG.md`, with a link to every change since the
previous release, instead of a list of pull request titles. A release
candidate shows the notes of the release it is a candidate for. The docs site
gains a [Changelog](https://raicing-ai.github.io/functualize/changelog/) page, with the changes merged since the
last release under *Coming next*. Contributors write each entry as a file in
`changelog.d/`, which towncrier collates at release time; `CHANGELOG.md` keeps
its form.
