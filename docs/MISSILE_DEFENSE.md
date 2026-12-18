# Missile defense — implementation status and engine analysis

Work in branch `hlnikniky/abm`; the correction has been exercised in the unmodified Steam 1.15 build 28 engine. Controlled engine trials are recorded below; complete matches and multiplayer acceptance remain outstanding. The requested hosted-game target is **150000 units per player**. A mod cannot set the native host cap: `tools/host_profile.py` applies the configured value to an explicitly selected preferences file, with a backup.

## Shared mechanics

`config/missile_defense.template` holds balance values. The shared mechanics template uses native projectile interception and per-unit resources; the ground and three tier templates add chassis and tier statistics. National definitions share a tier and have a mobile and deployed configuration. Factories continue producing the mobile IDs; A-235 is an in-place upgrade of A-135 and can return to its own mobile kit. The current A-235 modernization is free and retains identical tier-3 interception statistics; it is a designation upgrade, not a stronger fourth tier.

|Tier|Price|HP|Ammo|Seconds per restored interceptor|Autonomous / assisted chance|
|---|---:|---:|---:|---:|---|
|1|165000|1200|4|15|30% / 50%|
|2|330000|1800|6|12|40% / 70%|
|3|550000|2500|8|10|50% / 70%|

Ranges are 200 and 600 world units, measured from the launcher. The central launch interval is 2 game seconds. Native resource consumption removes one round and a firing gate before the shot action. The action evaluates `rnd(0,1)` exactly once and stores its result; random expressions do not run in periodic triggers. Resource gates prevent the native interceptor from ignoring the intended firing interval. Restoration is independent of radar and clamps at capacity.

The 2-second launch interval and 15/12/10-second restoration periods are minimum deadlines. The state action runs on a 1-game-second clock checked every eight frames, so reopening a gate or restoring a round can occur later by approximately one clock period plus the check delay. The interface's period values describe these configured deadlines, not frame-exact launch or restoration times. Missiles also have to become available to the native selector.

On an eligible attempt the stored roll selects a visible native interceptor (`bmdHit`) or a harmless expired projectile (`bmdMiss`). The successful interceptor is **not instant**: the engine homes it onto the live intercepted projectile (`f990q`), draws `common/bmd_interceptor_missile.png` (15×35, nose up, `drawSize: 0.8`, built-in smoke trail) on that same object, and removes the target and interceptor together on collision while firing `CUSTOM:bmdIntercept` at the impact point. Its speed 24 exceeds the fastest `bmdTarget` projectile speed 16, so a successful roll still catches every eligible target; target removal now occurs at the visible impact instead of at launch.

The engine removes the intercepted projectile whenever a native interceptor projectile collides, regardless of the configured damage or roll. A failed roll therefore cannot be a real homing interceptor. `bmdMiss` remains a harmless expired projectile, stationary at height -16 below targets selected with height >0 because the engine checks collision before life expiry. It only spawns the display-only `bmdVisual` through `spawnProjectilesOnCreate(offsetHeight=16)`: it flies toward the launch-time target point recorded by native interception, removes itself there, never carries `bmdTarget` tags or damage, and leaves the target alive. Because the engine does not pass the live projectile target (`f990q`) to spawned display projectiles, that failed-roll visual cannot track target movement after launch; this is the documented engine limitation. The interception roll, target removal and ammunition gates remain unchanged. Controlled native-engine trials confirm that each successful attempt removes its target only on interceptor collision and each failed attempt leaves it alive, while both consume one round. Nuclear targets are removed using `interceptProjectile_removeTargetLifeOnly:false`, which invokes clean projectile deletion instead of a normal impact. Reactor destruction is unchanged.

Native deterministic randomness is not proof of statistical independence between simultaneous launchers. `FunctionRnd` combines its metadata expression index with the unit's saved `bB` counter and the synchronized global tick/seed. Projectile creation increments that counter with the unit ID after the on-shoot action. Newly created units of the same type can therefore have correlated first-shot rolls on the same tick; this requires an explicit real-client test. One attempt still evaluates the random expression only once. Observed frequencies are recorded below; multiplayer and independence between simultaneous launchers are not established by these trials.

Deployment reuses the native `convertTo` mechanism from Iskander and Smerch. The BMD destination is a genuine `isBuilding: true` unit; the two reference units are not edited. A vehicle checks the building path map and nearby units before queuing and again before completing Deploy, and snaps to the checked tile's center before converting. Mobile launchers use one tile; the A-135/A-235 and Aegis Ashore kits check all nine tiles. The nearby-unit check is conservative around the edge of the footprint.

Conversion keeps the same object and tier, health, owner, magazine and upgrade identity. The Steam bytecode reads `self.timeAlive()` from the creation timestamp, not the action-conversion timestamp. Keep that clock and its saved reload/shot deadlines intact; the transition only clears the old mode's fire gates. Both states explicitly count toward the native unit cap. Range changes between 200 and 600 through the deployed unit's native range guide without converting between two radar states. The mobile state has no range guide.

## Radar support

Only completed owner radars tagged `bmdRadarOnline` participate. Existing cheap radar tags do not qualify. Both launcher and selected projectile position must have compatible coverage; range never grows beyond 600. Queries use nearest-unit spatial indexing. `createMarker(...,teamId=self.teamId)` uses the engine reusable coordinate reference, not a spawned temporary unit. Explicit team selection matters because the native action point otherwise carries a neutral marker.

The native candidate selector cannot pre-filter targets by the union of radar coverage. A radar-mode candidate outside all target coverage may therefore consume a failed attempt; inside 200 it falls back to autonomous probability, outside 200 its success probability is zero. This limitation must remain visible in testing and release notes. The displayed assisted chance applies to covered eligible targets. Coverage bonuses never stack. Power is a net resource balance; active stations check >=0, not >=350 again. See RADAR_NETWORK.md for construction reservation timing.

## Engine evidence and cost

Paths below are relative to `references/Tape/1.15p9/sources/com/corrodinggames/rts/`. References and photographs must not enter the distributed archive.

* `game/units/custom/p018b/C0396j.java`, `mo4560b`, `m4561a`, `m4562a`: turret traversal, candidate selection and reservation. The scanner calls unit affordability first, then traverses the global projectile list. It does **not** honor ordinary turret delay, `canShoot` or ordinary attack conditions. `interceptProjectiles_andTargetingGroundUnderDistance` concerns the terminal target coordinate, not radar coverage. Owner and allied sources are excluded by native team checks.
* `game/units/custom/C0451j.java`: affordability / consume / projectile creation appear as `m4275a`, `m4260b`, `m4280a` in scanner call sites; decompiler method aliases in the unit listing also use `m4989a`, `m4945b`, `m4998a`. The on-shoot action runs before alternate-projectile selection. These aliases must not be mistaken for separate engine capabilities.
* `game/units/custom/C0411bl.java`: loader for native interception tags, distances, altitude, resource usage and on-shoot actions. No invented probability INI key is used.
* `game/C0188f.java`: collision precedes expiry; instant projectile handling and interception target cleanup explain the success and miss paths.
* `game/units/custom/logicBooleans/LogicNumberFunction.java`, `FunctionRnd`: metadata random index and synchronized unit counter feed the deterministic random helper. The source call spells it `C0758f.m2310b`, but that alias denotes a float clamp in the adjacent decompiled listing; its deterministic helper is `m2308b(float,float,int)` -> `m2353a`. The shipped `1.15p9/game-lib.jar` bytecode resolves the discrepancy: `FunctionRnd.readNumber` calls `gameFramework.f.b:(FFI)F`, which scales by 1000, calls the synchronized integer helper `f.a:(III)I`, then divides by 1000. This verifies the actual random overload rather than relying on mixed deobfuscation aliases. `CreateMarker` returns the owning team's reusable marker.
* `game/units/custom/logicBooleans/UnitReference.java`, `NearestUnitReference`: delegates to `engine.f6121cc.m3792a`, the native spatial index, with relation, radius and completion filters. This is not a custom scan over all units.
* `C0451j.m4852dg/m4851dh`: completed-building borrow/release lifecycle. Availability at construction start is not a reservation for parallel unfinished builds.

For B eligible launcher turrets and P live projectiles, the native scan is O(B*P). The duplicate-reservation test itself traverses the projectile list; many matching candidates produce a worst-case O(B*P^2) bound. This is an analysis of loops, not a benchmark. Closing firing gates before the global scan limits eligible launchers during cooldown and empty magazines. One launcher uses a cheap clock predicate every eight frames, spatial refresh at most once per game second, and live rechecks on an actual shot. Radar refresh is once per second; there are no custom permanent missile searches or global radar loops. Query cost still depends on local spatial density. A 150000-unit host target does not establish acceptable frame time.

## Fixed failure: turret inheritance drops the callback

The installed engine's `custom.bn.a(bn)` (`C0411bl` in the reference tree) copies interception settings from the source turret but **does not copy `aC`, the `onShoot_triggerActions` callback**. The radar turret inherited its geometry, tag filters and costs but never called `bmdAttempt`. Consequently the radar path created the default miss projectile without rolling, closing the firing gate or advancing its shot deadline. This was reproduced in the actual engine and verified against its bytecode. The radar turret now explicitly declares `onShoot_triggerActions: bmdAttempt`, as the standalone turret already does. Both callbacks are checked at runtime and statically; there is still only one attempt implementation.

## Working and displayed radius

`interceptProjectiles_andUnderDistance` is 200 on the standalone turret and 600 on the assisted turret. Paid resource gates select the currently enabled mode; ordinary `maxAttackRange` does not constrain the native interceptor scan. The ground template separately updates the native `maxAttackRange` statistic to 0/200/600 for mobile/autonomous/assisted operation. `showRangeUIGuide: true` enables the selected-unit circle. In reference `C0451j.m4890ca()` the explicit guide flag draws the current `m4810m()` range even when ordinary attacks are disabled. Thus the rendering value and interception limit share the same central constants; no extra marker unit or particles are used. Standard maps use a 20-unit tile: 200/600 correspond to 10/30 cells. This does not claim support for nonstandard map tile scales.

Actual engine checks confirm `m()` changes to 200/600 and returns to 200 on radar destruction, disablement and negative net power. Pixel-level inspection of the selected circle and command colors in a visible match remains outstanding; the controlled harness uses `-nodisplay`.

## Actions and disposal

The shared actions template supplies English and Russian production descriptions and status tooltips: tier, price, health, capacity, restoration, both ranges/chances, paid failures and target coverage. Deploy and Undeploy have descriptions, cost zero and take eight game seconds. Radar enable/disable/status, A-135 to A-235 upgrade, Patriot conversion and naval retrofit also have localized descriptions. Restoration is automatic; no fictitious manual Reload button is added.

`action_modDispose` is inherited by every mobile and deployed ground state. It uses the mod's existing native `deleteSelf: true` removal pattern: immediate removal, no refund, no spawned replacement. There is no common older Dispose template to import. Existing Iskander and Smerch configurations are untouched. Native removal stops interception and removes unit-cap accounting; ground launchers reserve no global power. The naval template suppresses this ground-only action to preserve the existing ship's lifecycle.

## Reproducible real-engine checks

Run with a JDK and the installed Steam game:

```sh
bash tests/manual/run-bmd.sh "/path/to/Steam/steamapps/common/Rusted Warfare" BmdLive
bash tests/manual/run-bmd.sh "/path/to/Steam/steamapps/common/Rusted Warfare" BmdAcceptance
bash tests/manual/run-bmd.sh "/path/to/Steam/steamapps/common/Rusted Warfare" BmdVisual
```

The runner copies the mod to a separate temporary directory, uses an isolated profile, loads the real engine and does not edit the installed JAR or preferences. The maintained probe calls projectile update `a(1.0f)`: Java's `a(1)` resolves to sprite lookup `a(int)` and cannot test interception.

`BmdLive` exercises native conversion, occupied/out-of-map deployment rejection, health/owner/ammunition/reload-deadline preservation, both Dispose states, range values and 100 shot outcomes. It calls actions directly and therefore does not measure their queued eight-second duration. `BmdAcceptance` runs normal unit updates and periodic actions, native selection and RNG, then advances the actual interceptor projectiles until collision. Each attempt checks one-round consumption and target removal against the stored result. It additionally checks timing, empty/capped magazines, actual mod projectile definitions (eight conventional and both nuclear silos), owner-only radar support, manual disable/enable and net power thresholds. `BmdVisual` verifies the loaded 15×35 texture, visible native homing interceptor and smoke trail, target intact at launch and destroyed only on impact, fast moving-target tracking, no leftover hit/display projectiles, failed-roll display flight termination, simultaneous launchers, and a real moving nuclear projectile from the mod silo. Conventional weapon projectiles in `BmdAcceptance` are positioned in the test envelope; full match trajectory/impact behavior is a separate match test.

Previous complete engine run before the current probability rebalance, 2000 attempts per condition, seed **985157731**, Steam 1.15 build 28:

|Tier|Radar|Hits / attempts|Observed|Wilson 95% interval|Target|
|---|---|---:|---:|---:|---:|
|1|No|621 / 2000|31.05%|29.06–33.11%|30%|
|2|No|933 / 2000|46.65%|44.47–48.84%|45%|
|3|No|1213 / 2000|60.65%|58.49–62.77%|60%|
|1|Yes|1633 / 2000|81.65%|79.89–83.29%|80%|
|2|Yes|1806 / 2000|90.30%|88.92–91.52%|90%|
|3|Yes|1919 / 2000|95.95%|94.99–96.73%|95%|

These are actual native-engine attempts, not a mathematical simulation. Targets reflect the pre-rebalance probabilities of that run. Targets are separate and shot times advance; full statistical independence of native RNG samples has not been proven. Previous complete 12000-attempt runs are retained in [test-results/bmd-engine-2026-12-13.json](test-results/bmd-engine-2026-12-13.json); the synchronized-flight run, real moving nuclear projectile trial, simultaneous launchers and smoke checks are recorded in [test-results/bmd-visual-2026-12-16.json](test-results/bmd-visual-2026-12-16.json). An individual 95% interval can miss its true parameter; no balance value was adjusted to fit any run.

## Remaining match acceptance

The engine loads the final graphics and inherited definitions. This does not establish visual alignment, every team color, AI choices or multiplayer synchronization. Static regression checks cover all national definitions, while controlled behavioral trials use representative units of each tier and the RU radar.

Still required: visible selected-circle inspection; queued Deploy/Undeploy at terrain/water/footprint edges for all platforms; capture and save/load during reload; ally-only and overlapping radar networks; real generator loss and battery recovery rather than direct net-resource changes; simultaneous first-shot RNG correlation; two-client deterministic replays, mass volleys and measured frame times at increasing densities up to 150000 units. No performance or desync guarantee is inferred from loading or these controlled trials.

## Shared ground-system limit (December 2026 update)

`BMD_TOTAL_LIMIT` is now **10 per owner**, including native factory queues.
Every ground tier, national copy and deployed/mobile state shares `missileDefense`.
Factory queues and ordinary-Patriot PAC-3 upgrade queues reserve the same slots;
conversion of an already counted launcher retains one slot. Radars and ordinary AA
are excluded. The existing naval retrofit remains unchanged.
See [the update report](unit-update/README.md) for native-engine evidence and artwork.
