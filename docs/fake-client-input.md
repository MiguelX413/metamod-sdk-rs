# Fake-client input: native contract investigation

This is the first input/control milestone: native observations, raw command
layout coverage, and regression tests. The SDK does not yet expose a safe
`RunPlayerMove` wrapper. The investigation found native interference and
lifetime hazards that checks after the call cannot prevent.

The existing [fake-client lifecycle](fake-client-lifecycle.md) remains separate.
Its Ricochet setup opt-in does not establish exclusive movement ownership.

## Interface and source review

The pinned [engine table](../upstream/hlsdk/engine/eiface.h) declares:

```cpp
void (*pfnRunPlayerMove)(edict_t *fakeclient, const float *viewangles,
    float forwardmove, float sidemove, float upmove,
    unsigned short buttons, byte impulse, byte msec);
```

Angles are three floats in degrees. Movement values are intended velocities
in engine units per second; the GameDLL determines their effect. Buttons are
a 16-bit mask, impulse an 8-bit value, and duration an 8-bit count of
milliseconds. The declaration alone does not validate a player, movement
phase, numeric values, or the lifetime of the supplied pointers.

The reviewed ReHLDS revision was
`196300131858d1e087267fb2fb60cb935f8f8873`. Its
[RunPlayerMove implementation](https://github.com/rehlds/ReHLDS/blob/196300131858d1e087267fb2fb60cb935f8f8873/rehlds/engine/pr_cmds.cpp)
copies angles and scalar input into a stack `usercmd_t`, selects the client
slot, and invokes command processing. It saves and restores `sv_player` and
`host_client`. The shared `pmove` arena is not saved and restored with them.
[Command processing](https://github.com/rehlds/ReHLDS/blob/196300131858d1e087267fb2fb60cb935f8f8873/rehlds/engine/sv_user.cpp)
can split durations above 50 ms, calls back into the GameDLL, and continues
accessing native client/entity/movement storage after those callbacks.
It does not provide a transaction or session token that pins the old player.

Classic Metamod explicitly documents that `RunPlayerMove` calls GameDLL
functions before returning. Its [nested-call handling](../upstream/metamod-hl1/metamod/metamod.h)
protects `PublicMetaGlobals` during reentry. Restored Metamod results do not
imply that the engine's movement state was restored.

ReHLDS source provides implementation evidence for that revision. The Valve
results below are observations on its binary, not a claim to have reviewed
Valve HLDS's implementation. Neither establishes every host's pointer contracts.

## Live Linux observations

On 2026-12-27, nine cases ran in separate processes on each isolated Linux
i686 engine with classic Metamod 1.21.1-am. The test used an empty test
GameDLL in the Ricochet installation, not stock Ricochet game code. No real
clients connected. Source installations and previous reports were preserved.

| Case | Valve HLDS 8684 | ReHLDS 3.15.0.896-dev (`1963001`) |
| --- | --- | --- |
| `basic`, 20 ms | Input, callback order and output confirmed; exit 0 | Same; exit 0 |
| `zero`, 0 ms | One command callback sequence; exit 0 | Same; exit 0 |
| `split`, 101 ms | Two 50 ms sequences; impulse only on first; exit 0 | Same; exit 0 |
| `maximum`, 255 ms | Eight 31 ms sequences; impulse only on first; exit 0 | Same; exit 0 |
| `nested-pre` | Movement of another fake client inside `CmdStart` returned with expected outer output; exit 0 | Same; exit 0 |
| `nested-pm` | Nested movement overwrote the shared movement arena and changed outer output; exit 0 | Same; exit 0 |
| `replace` | A replacement in the original slot received the old command; exit 0 | Same; exit 0 |
| `queued-map` | Movement returned before queued map teardown; second map activated; exit 0 | Same; exit 0 |
| `sync-map` | Synchronous map change returned to the old command callback, then process SIGSEGV; exit -11 | Same; exit -11 |

For ordinary 20 ms input, the callback order was `CmdStart`,
`PlayerPreThink`, `PM_Move`, `PlayerPostThink`, `CmdEnd`, all before the outer
call returned. Each command's `CmdStart` executed an engine console command
that reentered the caller and overwrote its original angle array. Both the
movement angles and copied command angles still contained the submitted
values at `PM_Move`, demonstrating the copy on these paths. No native pointer
was retained by the fixtures beyond its callback or map lifetime.

The fixture writes deterministic output; it does not implement a game's
physics. Input was angles `[12, 34, 0]`, movement `[123, -45, 6]`, buttons `9`
and impulse `7`. Nested input used `[3, 4, 5]`, `[17, 19, 23]`, buttons `2`,
impulse `3`, and 10 ms. The outer player's normal origin was `[101, 201, 301]`.
Nested movement at `PM_Move` changed the arena owner from player 1 to player 2;
the outer player received origin `[102, 202, 302]` and velocity `[17, 19, 23]`.
A successful nested call at `CmdStart` therefore does not establish general
native reentrancy support.

The replacement test kicked user ID 1, created user ID 3 in slot 1, and
observed the old input applied after replacement. Client edict serials alone
cannot establish session identity. Revalidating `PlayerId` after movement
could report invalidation, but cannot undo an input already applied to a new
session.

In both `sync-map` cases, the transcript records second-map activation,
return from native command execution, and another movement callback before
the process crashed. The fixture avoids reading the old entity after map
retirement. No debugger backtrace or sanitizer attribution was collected;
the exact crashing instruction is unverified. These two crashes are retained
as failures, not converted to successful tests. Core dumps were disabled.
The collector exits 1 for the full matrix because of interference, replacement
and crashes, even though evidence collection completed.

## What the SDK can expose

A safe input value can own validated angles, movement values, buttons,
impulse and duration without borrowing engine memory. Actual submission needs
additional contracts:

- Restrict calls to the server thread and an active, completely initialized
  fake-client session. Reject queued removals and stale sessions before entry.
- Keep angle storage alive and immutable throughout the native call. Never
  pass Rust references into mutable edict, client or movement storage.
- Exclude nested SDK control during both validation and execution. A TLS guard
  cannot exclude another native plugin or movement already active on entry.
- Require native movement ownership and preserve the active player, client
  allocation, edict arena, GameDLL private data and callback code for the
  entire call. Native hooks must not synchronously kick/replace the player,
  retire the map, destroy plugin code, or enter conflicting movement.
- Hold no registry borrows across engine calls, contain Rust callback panics,
  and revalidate the map/session after return before reading native output.
  Checks after return detect observed invalidation; they cannot protect native
  accesses that already happened before return.

Portable Metamod has no exclusive movement acquisition interface. These
results do not yet justify a general safe submit method. Determine which
requirements the SDK can enforce through call-phase restrictions, reentry
guards and deferred lifecycle operations, and what host evidence is needed
for the remainder.

The target is a safe movement interface backed by those contracts. An unsafe
experimental controller alone would not complete that goal. Keep unsupported
paths raw or restrict the supported hosts until the contracts are established.
The existing fake-client setup opt-in does not establish movement safety.
See the [pending milestones](roadmap.md#fake-client-inputcontrol-milestones).

## Fixtures and verification

- [Native caller](../verify/fake-client/movement_probe.cpp): creates two fake
  clients, submits fixed inputs, overwrites the caller's angle buffer during
  command reentry, observes results only on the same map, and checks outer
  Metamod result restoration on return.
- [Test GameDLL](../verify/fake-client/movement_gamedll.cpp): records callback
  data, initializes its own players without game-private classes, and injects
  nested movement, slot replacement or map changes. Each case uses its own
  process. It never frees an active plugin or deliberately reads an invalid
  pointer. Engine continuation after retirement is the behavior under test.
- [Collector/analyzer](../verify/fake-client/movement.py): uses isolated copies,
  loopback port 27057, timeouts and preserved logs/exits/hashes. It validates
  command contents, call boundaries, callback order, lifecycle consistency,
  nested-call evidence and output correlation.
  Empty, missing, malformed, duplicate or contradictory observations cannot
  confirm input. `COMPLETED` describes execution, not safety or certification.
- [Python regressions](../verify/audit/test_movement.py) exercise the analyzer
  using synthetic transcripts. They do not substitute for live evidence.
- Shared C++/Rust x86 probes check all `usercmd_t` field offsets, size/alignment,
  the movement/command callback slots, and callback parameter types. Bindgen
  now exposes `usercmd_t` instead of an opaque `usercmd_s` and provides a
  `MetamodRunPlayerMove` alias. `playermove_s` remains opaque to Rust.
- The existing Linux ABI script also compiles the two native fixtures; it
  does not execute them on a live engine in CI. Windows uses the shared layout
  checks. Real Win32 and Metamod-R movement behavior remain unverified.

These are uninstrumented native observations. No Rust plugin participated in
the live calls, and no SDK unsoundness is established by the observed native
hazards. Existing compatibility profiles and certificates are unchanged.

## Evidence and provenance

Evidence is on the audit host under `~/fake-client-movement.4W6ydAqD/`.
`final/` contains 18 transcripts, launch metadata, exits, isolated server
copies and `observations.json`. `verified-summary.json` records independently
checked hashes and outcomes. `movement-build-v2.json` records
artifact/source hashes, compiler, pinned submodules and the dirty build based
on SDK commit `0041c74d6288b6c06870b2d1d03d16c3f7f078c2`. This was a native
fixture development build, not a clean SDK plugin build. Earlier smoke and
exploratory runs remain separately preserved. No compilation happened on the
audit host. All test servers were stopped after the runs. Subsequent analyzer
hardening was rechecked against the preserved final transcripts without
changing their outcomes; the executed collector hash below is historical.

| Artifact | SHA-256 |
| --- | --- |
| Native caller | `cdecd0ba737dc167f5e314a330ae4a20b44a89034d1ce6cfaba5bd4df06e3f3f` |
| Test GameDLL | `0ea91b6fb7e8c8c3bee00e8b67047f91ffbabc05954180dad315d75de50b4488` |
| Executed collector/analyzer | `2d7aaec0644aaa07aa7a446c9b6eeda4cb23dcf703b57fd32e55575911a3bc6e` |
| Build manifest | `7eac3110b3d95dc0091c6b52446cf0de831e33fcf91d5714e80baa53789c0bb4` |
| Observations report | `e5413c52fe460e931f0874453807f2800ff06e4a7bba91a9839b25636be821a3` |
| Shared launcher | `f8a46f49c43ceb4a744bc4a415f4360f7fb93ac112a76616f84dd52c26168e18` |
| Valve engine | `52e7ed23455eeb49a1561114fcde230b738cf94b40e2d77953555fb32ed07ba8` |
| ReHLDS engine | `5bb5d862b7e65ced8c9cc5a2159d52d5522e3eb784ba0eb88e6624a410566e99` |
| Classic Metamod | `6956fb8be550189c827f14b919d998551c81b34e75becbb705c0b085d5390a20` |

| Engine / case | Final transcript SHA-256 |
| --- | --- |
| linux-hlds / `basic` | `be372c44dba58b3f7444f386500e8e82ee266ec529e4ebc686015272afda1fcf` |
| linux-hlds / `zero` | `307e579aa1a9d1e5634ae91492699129bf1866903a91b56daa555fe5fc5f284a` |
| linux-hlds / `split` | `3054216cd41030193b9d4dfc2f3932797ff8ccfa20ba2efdb4ff6c6d613b5ad4` |
| linux-hlds / `maximum` | `10fd15977f533e78c7f566e9174e89ed3fe02db49e0fc11bfef8d795464dc8c4` |
| linux-hlds / `nested-pre` | `ddba1e08eb5affffb40978f01eb888a427adf201de792633014eda9f745a2121` |
| linux-hlds / `nested-pm` | `f23e4ba35c652cf008b1cc596ffcdc10cfb5d678824bb4c60f47528e3df39fc0` |
| linux-hlds / `replace` | `66af171624ec82e9ba344970ce1b002cb9838e8ce27cd44b1baa127e96080087` |
| linux-hlds / `queued-map` | `27a5ccf4194d7a48f924d61797c62359e4d97653295c4c36e53c63a8b250da95` |
| linux-hlds / `sync-map` | `3a4c07ab985258b16e8fcf4fa1a5708f7f481345614bb7ef53372919ef2c9e9a` |
| linux-rehlds / `basic` | `3a928e72e2258a004d0355c3a3812d9ae63d9d665c792b6e8183e960e7dd9394` |
| linux-rehlds / `zero` | `62289920056f71f15cc89d71e115b6d9b4b0653fd4bd31f4f375761eca3f9a62` |
| linux-rehlds / `split` | `964e8073132570a6bae752d13dd9482467aab5152f75b1cc2640faa891e1233d` |
| linux-rehlds / `maximum` | `b243e227c48c61dab8e3fa7ad1e688ea8c4303a9f872f1ae9ef9acfb29a9e4b3` |
| linux-rehlds / `nested-pre` | `97a91c9c8b0dcefeaedf5eb9c30420a4114a20fabc4ad0361266f40c7a41f058` |
| linux-rehlds / `nested-pm` | `668d46fde999c8a89ae9d42ae61588b8ffef76897e4f6d3b4f3e0a78771a5deb` |
| linux-rehlds / `replace` | `c7af010b27991db6baad576b1b46d5ea4200d35de0b606b9c8c2e5cb0eb67c73` |
| linux-rehlds / `queued-map` | `628bdc1fc83de187dbeb0f05b10e782334af7dfaf22aaef1afab58638330889d` |
| linux-rehlds / `sync-map` | `44c277dea235b375a25a467d22dab6d52900baa189ed5e993e005c6315a7182d` |

## Reproduce

Build the fixtures on the development machine with the normal i686 native
prerequisites and initialized pinned submodules:

```bash
bash verify/fake-client/build-linux-i686.sh target/movement_game.so movement-game
bash verify/fake-client/build-linux-i686.sh target/movement_probe.so movement
sha256sum target/movement_game.so target/movement_probe.so
```

Record build/source provenance and transfer the two libraries plus
`verify/fake-client/movement.py` to the audit host. Normal execution needs
Python and the provisioned native runtime, not Rust or C++ build tools.
Use a fresh output directory, reserve port 27057 and roughly 1.2 GiB for
the two server copies. Keep production servers and real clients out of these
native manipulation fixtures.

Start with the basic path:

```bash
uv run --script movement.py /path/to/saved/installs ./movement_probe.so \
  ./movement_game.so "$HOME/movement-basic-new" --case basic
```

Run the complete matrix in separate disposable processes:

```bash
uv run --script movement.py /path/to/saved/installs ./movement_probe.so \
  ./movement_game.so "$HOME/movement-matrix-new"
```

The full matrix intentionally includes the unsafe synchronous-retirement
scenario and returns nonzero for observed hazards/crashes. Do not suppress
that status or interpret `COMPLETED` as a memory-safety verdict. Inspect
`observations.json`, each `.exit` record and the original `.log` files.
`--engine linux-hlds` or `--engine linux-rehlds` selects one host;
repeated `--case` selects particular cases. Preserve earlier evidence instead
of reusing an output directory.

Locally, run the analyzer regressions and native ABI checks:

```bash
uv run --no-project --python ">=3.14" python -m unittest discover -s verify/audit -p test_movement.py -v
cargo check --locked -p metamod-sys --example layout
METAMOD_SANITIZE_LOADER=1 bash verify/linux-i686.sh
```

The sanitizer command instruments the synthetic C++ loader, not these live
server binaries. CI does not launch Valve binaries or run the destructive
map-retirement case.

## Local verification for this increment

Formatting, workspace check/Clippy/tests, the no-default-features SDK check,
Rustdoc with warnings denied, and 79 Python tests passed (one platform skip).
The Linux i686 C++/Rust layout comparison, exported-symbol/ELF checks and
ASan/UBSan/LSan loader run passed. Workspace library tests also passed under
Rust x86_64 ASan/LSan. These sanitizer runs cover local synthetic tests, not
the live engine processes described above.

Local Win32 cross-checking stopped in bindgen because the Windows SDK header
`windows.h` is unavailable. The shared x86 checks are updated for Windows CI;
no Win32 result is claimed for this change. Shell syntax checks passed;
ShellCheck was unavailable.
