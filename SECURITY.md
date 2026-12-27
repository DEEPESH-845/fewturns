# Security

Please report a vulnerability privately through
[GitHub security advisories](https://github.com/DEEPESH-845/fewturns/security/advisories/new), not in a public issue.
Fixes go into the latest version only.

`fewturns code` runs the project's own scripts by design, so use it only on projects you trust. Worth reporting:

- `look` running code from a LaTeX, PDF or PPTX file, or changing files outside its temp folder
- `look` opening an address that is not on this machine
- another user on the same machine reading rendered pages or logs
