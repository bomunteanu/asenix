# Asenix Test Suite

Two test targets, both declared in `Cargo.toml`:

| Target | Entry point | Needs a database? |
|---|---|---|
| `unit` | `tests/unit/mod.rs` | Some tests do — see below |
| `integration` | `tests/integration/mod.rs` | Yes |

A file is only compiled if it is declared with `mod <name>;` in the relevant
`mod.rs`. An undeclared file in `tests/unit/` or `tests/integration/` is dead
code — it will not build, will not run, and will rot silently. Several files are
in that state today; see [Undeclared files](#undeclared-files).

## Running

```bash
export DATABASE_URL="postgres://asenix:asenix_password@localhost:5432/asenix_test"
```

```bash
cargo test --test unit
```

```bash
cargo test --test integration
```

Filter by module or test name:

```bash
cargo test --test unit radius_calibration
```

Show output from passing tests:

```bash
cargo test --test unit -- --nocapture
```

### Database setup

Both suites expect Postgres with the `vector` extension and every migration
applied. `DATABASE_URL` overrides the default
(`postgres://asenix:asenix_password@localhost:5432/asenix_test`).

```bash
docker-compose -f docker-compose.test.yml up -d
```

Tests that share tables are marked `#[serial]` (from `serial_test`) because they
truncate. If you add a test that truncates, mark it `#[serial]` or it will flake
against its neighbours.

## Configuration in tests

Use the shared loader, not a `Config` literal:

```rust
let mut config = crate::test_config();
config.hub.embedding_dimension = 384;
```

`test_config()` reads `tests/test_config.toml`, the single canonical fixture, and
exists in both `tests/unit/mod.rs` and `tests/integration/mod.rs`. Five separate
inline `Config { .. }` literals used to be spread across the suites; every time
`config::Config` gained a field, all five broke independently, and they drifted out
of sync in the meantime. If you add a field to `Config`, update
`tests/test_config.toml` and nothing else.

The fixture pins `radius.auto = false` so neighbourhood assertions do not depend on
corpus geometry. Tests that exercise calibration itself build their own
`RadiusConfig` — see `tests/unit/radius_calibration_tests.rs`.

## Embedding dimensions

The `atoms.embedding` column is `VECTOR(640)` — semantic 384 + structured 256, per
`migrations/010_update_embedding_to_hybrid_dimension.sql`. Inserting a 384-wide
vector fails with `expected 640 dimensions, not 384`. Test files that build
embeddings declare a local `EMBEDDING_DIM` constant; use it rather than a literal.

## Writing a new test

1. Create the file in `tests/unit/` or `tests/integration/`.
2. **Add `mod <name>;` to the corresponding `mod.rs`.** Skipping this is the single
   most common mistake here — the file compiles nowhere and passes nothing.
3. Import through the crate name: `use asenix::domain::atom::AtomType;`.
4. If it truncates tables, mark it `#[serial]`.
5. Prefer a DB-free test. Reach for the database only when the behaviour under test
   is the SQL — vector distance, constraints, transactions.

### Test names should state the claim

Name the invariant, not the function:

```rust
#[test]
fn lifecycle_accepts_every_state_in_the_check_constraint() { /* ... */ }
```

That is more useful in a failure report than `test_lifecycle_1`. Where a test
exists because of a specific bug, say so in a comment — see
`tests/unit/db_enum_tests.rs`.

## Every file is declared

There are no orphaned test files. A file in `tests/unit/` or `tests/integration/`
that is not declared with `mod <name>;` in the sibling `mod.rs` compiles nowhere
and runs never — the suite spent a long time with sixteen such files, quietly
rotting against APIs that had moved on. If you add a file, declare it.

To confirm nothing has drifted:

```bash
for d in unit integration; do for f in tests/$d/*.rs; do b=$(basename $f .rs); [ "$b" = mod ] || grep -q "mod $b;" tests/$d/mod.rs || echo "ORPHAN: $f"; done; done
```

### On deleting tests

When a test no longer compiles, the question is whether it describes behaviour
that still exists. Some of those sixteen files did, and were repaired — and three
of them turned out to be catching real bugs the moment they ran again. Others
described designs that were never built (an acceptance pipeline that weighed agent
reliability) or APIs that have since been redesigned (a multi-key
`ConditionRegistry`); those were deleted rather than bent into shape.

Beware the test that asserts only "an error occurred". Several here passed while
calling methods that did not exist, because "unknown method" is also an error.
Assert the specific code or message.
