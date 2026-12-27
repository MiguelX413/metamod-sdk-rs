# Entity appearance live tests

On 2026-11-29, owned appearance snapshots passed on two isolated Linux i686
servers with classic Metamod 1.21.1-am and stock Ricochet. A 2026-12-26
follow-up passed on ReHLDS with Metamod-R 1.3.0.149 and the same GameDLL.
All three processes exited zero; no test servers remained running after the
runs. No clients were connected.

| Engine and manager | `rc_arena` | `rc_deathmatch` | Map transition |
| --- | --- | --- | --- |
| Valve HLDS build 8684 + classic Metamod | Model 28 → 29; slot 134 reused, serial 0 → 1 | Model 36 → 37; slot 86 reused, serial 0 → 1 | Old handles rejected; saved data unchanged |
| ReHLDS 3.15.0.896-dev (`1963001`) + classic Metamod | Model 2 → 3; slot 134 reused, serial 0 → 1 | Model 2 → 3; slot 86 reused, serial 0 → 1 | Old handles rejected; saved data unchanged |
| ReHLDS 3.15.0.896-dev (`1963001`) + Metamod-R 1.3.0.149 (`603a257`) | Model 2 → 3; slot 134 reused, serial 0 → 1 | Model 2 → 3; slot 86 reused, serial 0 → 1 | Old handles rejected; saved data unchanged |

These are uninstrumented feature observations on identified binaries, separate
from core v2 certification and memory-safety evidence. Win32, other GameDLLs and
client rendering remain unverified. Forced reentry during string lookup is
covered by controlled Rust/Miri and native fixtures, not these live runs. See the [appearance contracts](memory-safety-audit.md#entity-appearance-contracts).

## Assertions

The [native fixture](../verify/entity-appearance/fixture.cpp) precaches
`models/disc.mdl` and `models/disc_hard.mdl` during world spawn, then creates an
`info_target` through the GameDLL initializer. These names and assets are
Ricochet test dependencies; the SDK has no dependency on them.

The [Rust probe](../examples/engine-demo/examples/entity_appearance.rs) uses
only safe SDK calls. On each map it checks:

1. The initial model name and native index agree with the fixture. Skin,
   body, effects, sequences, frame, animation time/rate, all controller and
   blending bytes, scale, render mode/amount/color/effect, and colormap match
   distinct fixture values.
2. `SetModel` changes the model name and index without changing entity identity.
   New animation/rendering values are visible, and the saved earlier snapshot
   retains its original values and model-name bytes.
3. After native removal, saved handles cannot produce an appearance snapshot.
   The owned data remains readable and unchanged.
4. After the reuse delay, the original slot gets a new serial. The new identity
   produces a fresh snapshot; previous handles stay stale and their snapshots
   remain unchanged.
5. During deactivation and after the next activation, all saved handles are
   stale. The owned snapshots still match their original values. The complete
   create/change/remove/reuse sequence then passes on the second map.

Each final transcript contains two each of `APPEARANCE LIVE PASS`,
`CHANGED PASS`, `RETIRED PASS`, and `REUSED PASS`, and one `MAP PASS`, with no
`APPEARANCE FAIL`. Counts, exit records, transferred artifact hashes, and staged
component hashes were checked independently after each process stopped.
Observed model indices are map/host-specific integers, not portable resource IDs.

The fixture reserves capacity before creating entities, bounds reuse attempts
to 64 allocations, and releases temporary allocations. Map teardown owns the
remaining test entity. No plugin is forcibly unloaded. Source installations and
previous evidence directories were left untouched.

## Evidence and build provenance

Evidence remains on the audit host under `~/entity-appearance.GcxGWI/`:

- `run/` contains both isolated servers, final transcripts, launch arguments,
  component hashes and zero exit records.
- `summary.json` records independently checked counts, observations and hashes.
- `probe.so`, `fixture.so`, `run-linux.py` and `build-manifest.json` preserve the
  executed artifacts and build metadata.

The SDK implementation was commit
`fcf038dd69bb73e81f5aa490bc9b0a6b5173f14a`. The probe, native fixture and runner
were uncommitted development changes built against that SDK. They are **not**
clean builds of that commit. The manifest records source hashes, pinned
submodules, toolchains, target and artifact hashes. No compilation happened on
the audit host.

| Artifact | SHA-256 |
| --- | --- |
| Rust probe | `6803e4e66b92baa9f768f9ef60a78a62adc9e36f15cbf1230e43cc2e3fed3ab7` |
| Native fixture | `efc4116d5654866bb7f750407c1fd8af2cbb9dcabd07ba1f089d836d223120a6` |
| Executed runner | `3745f9e6a2130c23d2d0df8f009352867cb9675a6b89600bf9a7656d0d14cd23` |
| Build manifest | `1c0dc074d603d8215529262d49ddba63bce0fb6c024d77a08d4dfc5a03db2902` |
| Shared launcher | `f8a46f49c43ceb4a744bc4a415f4360f7fb93ac112a76616f84dd52c26168e18` |
| Valve engine module | `52e7ed23455eeb49a1561114fcde230b738cf94b40e2d77953555fb32ed07ba8` |
| ReHLDS engine module | `5bb5d862b7e65ced8c9cc5a2159d52d5522e3eb784ba0eb88e6624a410566e99` |
| Classic Metamod | `6956fb8be550189c827f14b919d998551c81b34e75becbb705c0b085d5390a20` |
| Stock Ricochet GameDLL | `57ea9f913b543d9fdfedcab43edfef8fcf5754fc9fada2bee6cac620eb4ce3e4` |
| Valve transcript | `d279c1a86e96a2ebee918c35ad9103b2d934aa1ba8c0335401aa8d5a243d1e61` |
| ReHLDS transcript | `41fce7fb432465030b920662e4914321da6cb454fae8da860b3cdfe42dd760c4` |

## Metamod-R follow-up

The follow-up used a fresh copy of the saved ReHLDS installation with
Metamod-R 1.3.0.149. The probe, native fixture and original build manifest
matched the classic runs byte for byte. No rebuild or new clean-build
provenance is claimed. The launcher, engine and stock GameDLL hashes also
matched the earlier ReHLDS run.

Evidence is under `~/entity-appearance-mmr.zq8frs9j/`. `run/` contains the
isolated server, transcript, launch metadata, component hashes and zero exit
record. `summary.json` records independently checked hashes, snapshots and
marker order. Both map suites passed, with the transition result between
them: `LIVE`, `CHANGED`, `RETIRED`, `REUSED`, `MAP`, then the four map-suite
results again. There were no fixture failure markers. The runner also exited
zero, and no test server remained running.

The executed runner came from commit
`1ad62f41e9dadfa2e6721d95a49f61efc2da3fe3`; its separate revision and hash are
recorded in `runner-provenance.json`. It includes the portable metadata-path
fix added after the initial classic runs. This runner revision does not
replace the probe/fixture build provenance above.

| Artifact | SHA-256 |
| --- | --- |
| Metamod-R module | `8bed09c362f6d9019ce7d88b9a19d1ad08eca26bf46c0ed32604fbea2d7ba7a9` |
| ReHLDS/Metamod-R transcript | `9c76e4366be153726a51b050d138a32d3c8373dc081d9e91b340bd43dd92ef21` |
| Launch metadata | `026dfdb129c770463e249137f8dced08d1493ec318db9ba8f263f3dcc3d70762` |
| Executed follow-up runner | `8742ee12b566b1abd4881f49ac9818e5a4ca2164a64dda17af00f448dfca5c37` |

## Reproduce

On the development machine, with pinned submodules and the Linux i686 build
prerequisites installed:

```bash
bash verify/entity-appearance/build-linux-i686.sh target/appearance_fixture.so
sha256sum target/appearance_fixture.so \
  target/i686-unknown-linux-gnu/release/examples/libentity_appearance.so
```

Record actual source/build provenance alongside the binaries. Transfer both
libraries and the shared `verify/entity-relationships/run-linux.py` to the audit
host. With trusted saved installations and runtime dependencies already present:

```bash
uv run --script run-linux.py \
  "$HOME/ricochet-audit-lab/runs/20261122T115759Z-6890/installs" \
  ./libentity_appearance.so ./appearance_fixture.so \
  "$HOME/entity-appearance-new-run" --probe appearance
```

For ReHLDS with Metamod-R only, use a separate output directory and the same
prebuilt fixtures:

```bash
uv run --script run-linux.py \
  "$HOME/ricochet-audit-lab/runs/20261122T115759Z-6890/installs" \
  ./libentity_appearance.so ./appearance_fixture.so \
  "$HOME/entity-appearance-mmr-new-run" \
  --probe appearance --engine linux-rehlds --metamod metamod-r
```

The output directory must not exist. Reserve port 27057 and about 1.2 GiB for
the two server copies (one copy for the Metamod-R command). The shared runner
defaults to relationship testing; `--probe appearance` adds the model-change
phase and selects appearance transcript checks. It binds loopback, uses
hyphen-free configuration paths, and requires complete transcripts and zero
exits. Do not connect clients to this
native manipulation fixture. Preserve failed runs rather than overwriting them.
Rust and C++ tools are not needed on the audit host to execute these prebuilt
fixtures.
