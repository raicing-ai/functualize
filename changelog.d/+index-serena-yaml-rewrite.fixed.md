**Running the index surfaces no longer rewrites the tracked
`.serena/project.yml`.** Both the preflight probe and the finalize rebuild
invoked an unpinned Serena from git, whose newer template re-saved the tracked
config on load. Both now pin
`git+https://github.com/oraios/serena@v2.1.0`, whose project configuration
schema matches the committed file; bump the pin together with that config.
