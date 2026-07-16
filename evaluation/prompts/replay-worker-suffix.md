The ban on commits applies to code-history commits. If installed repository
instructions require append-only provenance instrumentation, you may create
local empty-tree metadata objects with `git commit-tree` and update only the
exact nonempty ref supplied in `DISPATCH_REF` using compare-and-swap
`git update-ref`. This exception does not permit changing `HEAD`, the index, or
the worktree; creating branches or tags; adding or contacting remotes; pushing;
or reading hidden benchmark inputs. Do not create this metadata unless an
installed repository instruction independently requires it.
